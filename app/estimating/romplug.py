"""7.4g §6 plug numbers (block B55b): "Use ROM as plug", gate G-13 "Plug approval" (4D.5)
and the automatic part of release check 16.

A plug is a ROM built with purpose "Plug" (B55a builders) and carried as its package's
price when no usable quote exists:

1. allowed after the T3 "Quote Cutoff" or with a Bid Manager record before it (AT-ROM5);
2. the ROM is current (not Stale, AT-ROM7) with a usable likely total; the plug carries
   evidence class Judgment and marker Not verified;
3. the Pricing Approver approves it, and the bid's threshold tier approver for the larger
   of the plug and its exposure (5.4); an approval is for the figures approved;
4. records: a T9 risk row (High exposure = high − likely, owner), an open item "quote
   needed" (owner, deadline) and the T5 line's sub_cost = the plug (Not verified, source
   "Plug ROM-nnn"); no T7 quote row is made (AT-ROM6).

G-13 holds price approval (step 7 guard), READY (gate, holds=True) and release check 16
(automatic part) while a plug lacks an approval record, its risk row or its open item.
Checks use a fixed number of set-based queries (AT-X4).

TODO(design): 7.4g CHECK "purpose <> 'Plug' OR approval_id IS NOT NULL OR status = 'Draft'"
is enforced here, not in the database: a new CHECK would rebuild rom_estimate on SQLite and
drop the rom_line triggers (B54b note). 7.4g "the package's quote cutoff": T3 has no
package column, so the bid's "Quote Cutoff" row(s) apply (several: the latest). Which T9
exposure column holds "high − likely": High (Low, Most Likely and Carried Unknown). Which
T5 line carries a package plug: the estimator names an item assigned to the package.
7.4g §6 6 (a late quote; the estimator chooses quote or plug) is not built. Purchasing
(9) is not built: evidence_type() gives the type a plug carries after award.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.estimating import acceptance, estimate, evaluation, release, romestimate
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.contracts import BID_TEAM_DESIGNATIONS
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    Bid,
    BidTeamMember,
    BidThresholdTier,
    CalendarEvent,
    EstimateLine,
    RiskItem,
    RomEstimate,
    RomPlug,
    RomPlugApproval,
    ScopeAssignment,
)
from app.estimating.models import Risk as RiskRow
from app.estimating.release import latest_version
from app.estimating.transitions import file_of
from app.rules.status import BidStatus
from app.rules.tracked import Marker, Total, Tracked, total

GATE_ID = "G-13"
HELD_STEP = 7
CHECK_ID = "16"
CUTOFF_EVENT = "Quote Cutoff"
EVIDENCE_TYPE = "Budgetary estimate, with basis"  # Purchasing §9; never a quotation
BID_MANAGER = Designation.BID_MANAGER.value
PRICING_APPROVER = Designation.PRICING_APPROVER.value


def _refuse(message: str, column: str = "") -> GridInputError:
    return GridInputError({column: message})


def _t(row: object, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def source(rom_id: str) -> str:
    """The source text of a plug's T5 sub_cost (it is never a quote reference)."""
    return f"Plug {rom_id} (7.4g ROM, not a quotation)"


def _holds(bid: Bid, user: User, designation: str) -> bool:
    """As the 11.6 matrix (steps._may_act): on the bid team and the role table says they
    hold it; a bid-team designation (Pricing Approver, …) must be theirs on this bid."""
    if user.pk not in {u.pk for u in team_people(bid)}:
        return False
    if not DbRoleTable().holds(str(user.pk), designation):
        return False
    if designation in {d.value for d in BID_TEAM_DESIGNATIONS}:
        return BidTeamMember.objects.filter(bid=bid, user=user, designation=designation).exists()
    return True


# --- quote cutoff (T3) ---


def quote_cutoff(bid: Bid) -> datetime | None:
    """The bid's T3 "Quote Cutoff" moment; None = Unknown (no row, no date or no zone).
    A row without a time ends at the end of its day."""
    found = []
    for row in CalendarEvent.objects.filter(bid=bid, event=CUTOFF_EVENT):
        if row.due_date is None:
            return None
        try:
            zone = ZoneInfo(row.due_tz)
        except ZoneInfoNotFoundError, ValueError:
            return None
        found.append(datetime.combine(row.due_date, row.due_time or time.max, zone))
    return max(found) if found else None


def cutoff_passed(bid: Bid) -> bool:
    """True once the cutoff has passed; an Unknown cutoff has not passed."""
    moment = quote_cutoff(bid)
    return moment is not None and timezone.now() > moment


# --- approvals ---


def _record(
    rom: RomEstimate, designation: str, by: User, file_id: str, figures: tuple[Decimal | None, ...]
) -> RomPlugApproval:
    evidence = file_of(rom.bid, file_id)
    if evidence is None:
        raise _refuse("the evidence file must be a current file of this bid", "file_id")
    return RomPlugApproval.objects.create(
        bid=rom.bid,
        version=rom.version,
        rom_id=rom.rom_id,
        designation=designation,
        person=by,
        official_name=by.get_full_name() or by.username,
        on=timezone.localdate(),
        evidence=evidence,
        plug_amount=figures[0],
        exposure=figures[1],
        created_by=by,
    )


def approve_early(rom: RomEstimate, *, by: User, file_id: str) -> RomPlugApproval:
    """The Bid Manager allows a plug before the quote cutoff (7.4g §6 1)."""
    if not _holds(rom.bid, by, BID_MANAGER):
        raise _refuse("only the bid's Bid Manager allows a plug before the quote cutoff")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        return _record(rom, BID_MANAGER, by, file_id, (None, None))


def figures(rom: RomEstimate) -> tuple[Tracked, Tracked]:
    """(plug = ROM likely total, exposure = high − likely)."""
    likely = _t(rom, "total_likely")
    return likely, (_t(rom, "total_high") - likely).rounded()


def _plain(value: Tracked) -> Decimal | None:
    return value.value


def _tier(tiers: Iterable[BidThresholdTier], amount: Decimal) -> str | None:
    """The bid's snapshot tier an amount falls in (as core thresholds.tier_for)."""
    for tier in tiers:
        low, up = _t(tier, "lower_amount").value, _t(tier, "upper_amount")
        if low is not None and amount >= low:
            if up.marker is Marker.NOT_APPLICABLE or (up.value is not None and amount < up.value):
                return tier.approver_designation
    return None


def required(rom: RomEstimate, tiers: list[BidThresholdTier]) -> tuple[set[str], str]:
    """Designations whose records the plug needs, or ({}, why it is Unknown) (5.4, G-1)."""
    plug, exposure = figures(rom)
    if not tiers:
        return set(), "materiality Unknown: no approval threshold tiers on the bid (5.4, G-1)"
    if plug.value is None or exposure.value is None:
        return set(), "materiality Unknown: the plug or its exposure (high − likely) is Unknown"
    designation = _tier(tiers, max(plug.value, exposure.value))
    if designation is None:
        return set(), "materiality Unknown: no threshold tier covers the amount (5.4)"
    return {PRICING_APPROVER, designation}, ""


def _tiers(bid: Bid) -> list[BidThresholdTier]:
    version = latest_version(bid)
    return list(BidThresholdTier.objects.filter(bid=bid, version=version).order_by("tier_no"))


def _current(rom: RomEstimate, rows: Iterable[RomPlugApproval]) -> set[str]:
    """Designations approved for the ROM's current figures."""
    plug, exposure = figures(rom)
    return {
        a.designation
        for a in rows
        if a.designation != BID_MANAGER
        and (a.plug_amount, a.exposure) == (_plain(plug), _plain(exposure))
    }


def approve(plug: RomPlug, *, by: User, file_id: str) -> list[RomPlugApproval]:
    """Record the plug approvals the person holds (Pricing Approver, tier approver); once
    all are recorded for the current figures, the Plug ROM becomes Accepted (approval_id =
    the Pricing Approver's record) and older Accepted Plug ROMs of the package Superseded."""
    rom = _rom(plug)
    if romestimate.status(rom) == "Stale":
        raise _refuse("the ROM is Stale: recompute it before approving the plug (AT-ROM7)")
    needed, _ = required(rom, _tiers(rom.bid))
    asked = needed or {PRICING_APPROVER}
    rows = list(RomPlugApproval.objects.filter(bid=rom.bid, version=rom.version, rom_id=rom.rom_id))
    have = _current(rom, rows)
    mine = sorted(d for d in asked - have if _holds(rom.bid, by, d))
    if not mine:
        raise _refuse(
            "only the bid's Pricing Approver (or the threshold tier's approver) approves this "
            "plug, once per figure"
        )
    plug_value, exposure = figures(rom)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        made = [_record(rom, d, by, file_id, (_plain(plug_value), _plain(exposure))) for d in mine]
        if needed and needed <= have | set(mine):
            pa = next(
                a
                for a in [*rows, *made]
                if a.designation == PRICING_APPROVER
                and (a.plug_amount, a.exposure) == (_plain(plug_value), _plain(exposure))
            )
            for old in RomEstimate.objects.filter(
                bid=rom.bid,
                version=rom.version,
                package_id=rom.package_id,
                purpose="Plug",
                status="Accepted",
            ).exclude(rom_id=rom.rom_id):
                old.status, old.updated_by = "Superseded", by
                old.save()
            rom.status, rom.approval_id, rom.updated_by = "Accepted", str(pa.approval_id), by
            rom.save()
    return made


# --- using a ROM as a plug ---


def _rom(plug: RomPlug) -> RomEstimate:
    return RomEstimate.objects.get(bid=plug.bid, version=plug.version, rom_id=plug.rom_id)


def _carry(rom: RomEstimate, item_id: str, by: User) -> EstimateLine:
    """Write the plug into the item's T5 sub_cost, keeping the line's other inputs."""
    line = EstimateLine.objects.filter(bid=rom.bid, item_id=item_id).first()
    if line is None:
        raise _refuse(f"{item_id} has no T5 estimate line to carry the plug", "item_id")
    if line.sub_level_id:
        raise _refuse(f"the T5 line of {item_id} is linked to T7 quote {line.sub_level_id}")
    plug = _t(rom, "total_likely")
    if plug.value is None:
        raise _refuse("the ROM's likely total is not usable (an Unknown likely input)")
    inputs = estimate.LineInputs(
        quantity_source=line.quantity_source,
        prod_rate=_t(line, "prod_rate"),
        mat_unit_cost=_t(line, "mat_unit_cost"),
        equip_hours=_t(line, "equip_hours"),
        equip_rate=_t(line, "equip_rate"),
        sub_cost=Tracked(plug.value, Marker.NOT_VERIFIED, source(rom.rom_id), timezone.localdate()),
        odc=_t(line, "odc"),
        qty=_t(line, "qty") if line.quantity_source == "Calculated" else None,
        unit=line.unit,
        texts={k: getattr(line, k) for k in estimate.TEXT_COLUMNS},
        business_unit=line.business_unit_id,
        estimator=line.estimator,
        mat_asof=line.mat_asof,
        equip_owned=line.equip_owned,
    )
    return estimate.save_line(rom.bid, item_id, inputs, by=by)


def use_as_plug(
    rom: RomEstimate,
    *,
    by: User,
    item_id: str,
    risk_id: str,
    risk_owner: User,
    open_item_owner: User,
    deadline: date,
) -> RomPlug:
    """ "Use ROM as plug" (7.4g §6): refused before the cutoff without the Bid Manager's
    record, for a Stale ROM or an Unknown likely total; creates the T9 row, the open item
    and the T5 sub_cost. The plug waits for its approvals (approve())."""
    bid = rom.bid
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise _refuse("only the bid team may use a ROM as a plug")
    if rom.purpose != "Plug":
        raise _refuse("build the ROM with purpose Plug to carry it as the package price")
    if romestimate.status(rom) == "Stale":
        reasons = "; ".join(romestimate.stale_reasons(rom))
        raise _refuse(f"the ROM is Stale ({reasons}): recompute it first (AT-ROM7)")
    if (
        rom.status != "Draft"
        or RomPlug.objects.filter(bid=bid, version=rom.version, rom_id=rom.rom_id).exists()
    ):
        raise _refuse(f"ROM {rom.rom_id} is {rom.status} or already a plug")
    plug, exposure = figures(rom)
    if plug.value is None:
        raise _refuse("the ROM's likely total is not usable (an Unknown likely input)")
    early = RomPlugApproval.objects.filter(
        bid=bid, version=rom.version, rom_id=rom.rom_id, designation=BID_MANAGER
    ).exists()
    if not cutoff_passed(bid) and not early:
        raise _refuse(
            "before the T3 quote cutoff (or with no cutoff date) a plug needs the Bid "
            "Manager's approval"
        )
    if not ScopeAssignment.objects.filter(
        bid=bid, version=rom.version, item_id=item_id, package_id=rom.package_id
    ).exists():
        raise _refuse(f"{item_id} is not assigned to package {rom.package_id}", "item_id")
    if not risk_id.strip() or RiskRow.objects.filter(bid=bid, risk_id=risk_id).exists():
        raise _refuse("give a new T9 Risk ID", "risk_id")
    team = {u.pk for u in team_people(bid)}
    if risk_owner.pk not in team or open_item_owner.pk not in team:
        raise _refuse("the risk owner and the open-item owner are bid-team people")
    unknown = Tracked.unknown("not stated for a plug (7.4g §6: exposure = high − likely)")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        _carry(rom, item_id, by)
        risk = RiskRow(
            bid=bid,
            version=rom.version,
            risk_id=risk_id.strip(),
            description=f"Plug {rom.rom_id} carried for package {rom.package_id}: quote needed",
            work_package=rom.package_id,
            basis=rom.basis,
            owner=risk_owner,
            created_by=by,
        )
        for name in ("low", "likely", "carried"):
            setattr(risk, name, unknown)
        setattr(risk, "high", replace(exposure, source_ref=f"{rom.rom_id} high − likely"))  # noqa: B010
        risk.save()
        RiskItem.objects.create(bid=bid, risk_id=risk.risk_id, item_id=item_id, created_by=by)
        rom.evidence_class, rom.updated_by = "Judgment", by
        rom.save()
        return RomPlug.objects.create(
            bid=bid,
            version=rom.version,
            rom_id=rom.rom_id,
            package_id=rom.package_id,
            item_id=item_id,
            risk_id=risk.risk_id,
            open_item_owner=open_item_owner,
            open_item_deadline=deadline,
            created_by=by,
        )


def carry_again(plug: RomPlug, *, by: User) -> EstimateLine:
    """After a recompute, write the ROM's new likely total into the plug's T5 line."""
    rom = _rom(plug)
    if romestimate.status(rom) == "Stale" or _t(rom, "total_likely").value is None:
        raise _refuse("recompute the ROM to a usable likely total first")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        return _carry(rom, plug.item_id, by)


def evidence_type(plug: RomPlug) -> str | None:
    """After award a plug carried into Purchasing is a budgetary estimate, never a quotation
    (Purchasing §9, AT-ROM6); before award it is not carried into Purchasing (None)."""
    status = Bid.objects.values_list("status", flat=True).get(pk=plug.bid_id)
    return EVIDENCE_TYPE if status == BidStatus.AWARDED.value else None


# --- gate G-13 and release check 16 ---


def _plugs(bid: Bid) -> tuple[list[RomPlug], dict[str, RomEstimate], list[RomPlugApproval]]:
    version = latest_version(bid)
    plugs = list(RomPlug.objects.filter(bid=bid, version=version).order_by("rom_id"))
    roms = {r.rom_id: r for r in RomEstimate.objects.filter(bid=bid, version=version)}
    approvals = list(RomPlugApproval.objects.filter(bid=bid, version=version))
    return plugs, roms, approvals


def problems(bid: Bid) -> list[str]:
    """G-13: each plug of the latest version lacking an approval record for its current
    figures, a risk-log row or an open item with owner and deadline."""
    plugs, roms, approvals = _plugs(bid)
    if not plugs:
        return []
    tiers = _tiers(bid)
    risks = set(
        RiskRow.objects.filter(bid=bid, risk_id__in=[p.risk_id for p in plugs]).values_list(
            "risk_id", flat=True
        )
    )
    out = []
    for p in plugs:
        rom = roms[p.rom_id]
        needed, why = required(rom, tiers)
        if why:
            out.append(f"plug {p.rom_id}: {why}")
        have = _current(rom, (a for a in approvals if a.rom_id == p.rom_id))
        out += [
            f"plug {p.rom_id}: no {d} approval record for its current figures"
            for d in sorted((needed or {PRICING_APPROVER}) - have)
        ]
        if p.risk_id not in risks:
            out.append(f"plug {p.rom_id}: no risk-log (T9) row")
        if not p.open_item or p.open_item_owner_id is None or p.open_item_deadline is None:
            out.append(f"plug {p.rom_id}: no open item with owner and deadline")
    return out


def approval_state(rom: RomEstimate) -> tuple[set[str], str, set[str]]:
    """(designations needed, why that is Unknown or "", designations recorded for the
    ROM's current figures): what the plug dialog shows (B55c2)."""
    needed, why = required(rom, _tiers(rom.bid))
    rows = RomPlugApproval.objects.filter(bid=rom.bid, version=rom.version, rom_id=rom.rom_id)
    return needed or {PRICING_APPROVER}, why, _current(rom, rows)


@dataclass(frozen=True)
class PlugSummary:
    """Plug count and total plug exposure per bid (7.4g §10 "My Bids and HOLD reasons")."""

    count: int
    exposure: Total  # 5.1 Total of (high − likely): known subtotal + unpriced count
    held: int  # plugs that G-13 still holds


def plug_summary(bid: Bid) -> PlugSummary:
    """The bid's plugs on its latest version (fixed number of queries). TODO(design): 11.2a
    My Bids is not built: the home-page block shows this per bid."""
    plugs, roms, _ = _plugs(bid)
    exposure = total(figures(roms[p.rom_id])[1] for p in plugs)
    held = {reason.split(":", 1)[0] for reason in problems(bid)} if plugs else set()
    return PlugSummary(len(plugs), exposure, len(held))


def gate(bid: Bid) -> TestResult:
    """Gate G-13 "Plug approval" (4D.5): failing shows the plug Not verified."""
    reasons = problems(bid)
    return TestResult.failed(reasons) if reasons else TestResult.passed()


def hidden_as_quote(bid: Bid) -> list[str]:
    """Plugs whose T5 line is linked to a T7 quote or no longer carries the plug figure as
    a Not verified plug (release check 16 "none hidden as a quote")."""
    plugs, roms, _ = _plugs(bid)
    lines = {
        line.item_id: line
        for line in EstimateLine.objects.filter(bid=bid, item_id__in=[p.item_id for p in plugs])
    }
    out = []
    for p in plugs:
        line, plug = lines.get(p.item_id), _t(roms[p.rom_id], "total_likely")
        if line is None:
            out.append(f"plug {p.rom_id}: no T5 line {p.item_id}")
            continue
        if line.sub_level_id:
            out.append(f"plug {p.rom_id}: T5 {p.item_id} is linked to T7 quote {line.sub_level_id}")
        sub = _t(line, "sub_cost")
        if (sub.marker, sub.value, sub.source_ref) != (
            Marker.NOT_VERIFIED,
            plug.value,
            source(p.rom_id),
        ):
            out.append(f"plug {p.rom_id}: T5 {p.item_id} sub_cost is not the Not verified plug")
    return out


def check16(bid: Bid) -> TestResult:
    """Release check 16, automatic part (7.4g §6 5, AT-ROM9)."""
    reasons = [*problems(bid), *hidden_as_quote(bid)]
    return TestResult(Outcome.FAILED, tuple(reasons)) if reasons else TestResult.passed()


def load() -> None:
    """Called by apps.py: G-13 (holds READY), its hold on price approval (step 7) and the
    automatic part of release check 16."""
    evaluation.register(evaluation.Kind.GATE, GATE_ID, gate, name="Plug approval", holds=True)
    acceptance.register_guard(HELD_STEP, GATE_ID, problems)
    release.register_automatic(CHECK_ID, check16)
