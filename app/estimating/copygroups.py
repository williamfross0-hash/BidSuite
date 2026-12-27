"""Start a new bid from a past bid, second part: the copied groups (block B84b; design
7.3c, 4D.2 item 4, 4D.5).

copy_groups() copies the scope structure, estimate structure, wording and risk prompts
groups of a past bid version into the new bid that copyfrom.start_copy() has just
started, in the same transaction. Every copied row arrives as Not verified with
provenance CopiedFromBid and a reference to its source row (a copied_row record);
copied Tracked values carry the marker Not verified and the source "CopiedFromBid
<bid no> v<seq> <copy date>". Version-scoped rows (trade packages, scope assignments,
qualifications) are read from the chosen version and written to the new bid's version 1;
bid-level rows (T5, T6, T9, exclusions) are read from the past bid and written to the
new bid. Nothing is written to the past bid. 7.3c "never copied" stays behind: documents,
T1-T3, quantities, quotes and leveling, ROM values, plugs, prices, the wage decision and
regulatory checks, approvals, Missing Inputs, AI proposals and logs. Gates are not
copied: evaluation works them out on the new bid itself.

Build choices (B84b plan, standing approval 2026-12-05), each TODO(design) (7.3c):
- New Item IDs: each source item a copied row refers to gets one new item from
  core.items.next_item_id(new bid, <first segment of the source Item ID>; "EST" when
  that is not letters and digits), origin EST (the new bid has no takeoff), description
  and cost code copied, current_rev blank (6.2 gives no first value). T5 lines are
  Calculated with the quantity Unknown.
- T5: only the fields 7.3c lists (description, unit, cost code, crew, production rate
  with its basis, labor classification); work package, bid item and takeoff revision are
  not listed and not copied; the wage-decision text is left blank (wage decisions never
  copy); labor rates come from the new bid's own rate snapshot (estimate.save_line).
- T6: category, basis, applies-to, type and duration unit; the rate only on "% of Cost"
  lines (a percentage). Fixed and Per Duration rates are amounts (prices): Unknown.
  Base amount and duration are Unknown; approver, source approval, OCIP enrolment,
  contingency owner and the activity link are not copied.
- Scope: trade packages keep performer and make-or-buy basis (approval cleared;
  drawing references point at the past bid's documents and are not copied). An
  "Allowance" assignment arrives as Unknown (allowances carry amounts and are not a
  7.3c group); an "Excluded" one keeps its exclusion only when Wording is ticked,
  otherwise Unknown. The distribution list is kept in copied_row.detail, not as
  sub_invitation rows (nobody has invited anyone on the new bid).
- Wording: every qualification kind (Qualification, Clarification, Assumption,
  Substitution) and the exclusions; the T1 link (permitted_req_id) is cleared and the
  prime is matched by name. "Qualification claims keep their links to company evidence
  records": claims hang off evaluation factors taken from T1 and their evidence is a bid
  file; no company evidence table exists, so claims are not copied.
- Risk prompts: description, category, work package, basis and affected items; low,
  likely, high and carried Unknown, treatment blank, material Unknown, status "Open",
  the owner is the person copying (owner is required).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from django.db import transaction
from django.utils import timezone

from app.core import items as item_service
from app.core.audit import audit_context
from app.core.models import Item, ItemOrigin, User
from app.estimating import estimate, markups
from app.estimating.grids import team_people
from app.estimating.models import (
    Bid,
    BidVersion,
    CopiedRow,
    EstimateLine,
    Exclusion,
    Markup,
    Qualification,
    Risk,
    RiskItem,
    ScopeAssignment,
    SubInvitation,
    TradePackage,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

NOT_COPIED = "not copied from the past bid (7.3c)"
FALLBACK_PREFIX = "EST"  # TODO(design): a source Item ID whose first segment is not alnum
OPEN = "Open"  # TODO(design): 7.3c "as open rows to review"; T9 status is free text


@dataclass
class _Copy:
    """One copy in progress: the source, the new bid and the Item ID map."""

    user: User
    source: Bid
    version: BidVersion
    new: Bid
    new_version: BidVersion
    stamp: str
    items: dict[str, str] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)

    def record(self, group: str, table: str, row_key: str, source_key: str, **detail: str) -> None:
        CopiedRow.objects.create(
            bid=self.new,
            group=group,
            table=table,
            row_key=row_key,
            source_bid=self.source,
            source_version=self.version,
            source_key=source_key,
            detail=detail,
            created_by=self.user,
        )
        self.counts[table] = self.counts.get(table, 0) + 1

    def copied(self, t: Tracked) -> Tracked:
        """A copied Tracked value: Not verified with its value, source CopiedFromBid.
        Unknown and Not applicable keep their marker and reason (never zero)."""
        if t.value is None:
            return Tracked(None, t.marker, source_ref=self.stamp, reason=t.reason or NOT_COPIED)
        return Tracked(t.value, Marker.NOT_VERIFIED, source_ref=self.stamp, as_of=date.today())

    def item(self, group: str, source_id: str | None) -> str | None:
        """The new bid's Item ID for a source item, issued once by the Item ID service."""
        if not source_id:
            return None
        if source_id not in self.items:
            src = Item.objects.get(bid=self.source, item_id=source_id)
            head = source_id.split("-", 1)[0]
            prefix = head if head.isascii() and head.isalnum() else FALLBACK_PREFIX
            new_id = item_service.next_item_id(self.new.bid_id, prefix)
            item_service.create_item(
                bid_id=self.new.bid_id,
                item_id=new_id,
                origin=ItemOrigin.EST,
                description=src.description,
                current_rev="",
                created_by=self.user,
                cost_code=src.cost_code,
            )
            self.items[source_id] = new_id
            self.record(group, "item", new_id, source_id)
        return self.items[source_id]


def _unknown() -> Tracked:
    return Tracked.unknown(NOT_COPIED)


def _scope(c: _Copy) -> None:
    """Trade packages and the distribution list (7.3c scope structure)."""
    packages = TradePackage.objects.filter(bid=c.source, version=c.version)
    for p in packages.order_by("package_id"):
        TradePackage.objects.create(
            bid=c.new, version=c.new_version, package_id=p.package_id, title=p.title,
            scope_description=p.scope_description, inclusions_to_confirm=p.inclusions_to_confirm,
            exclusions_to_confirm=p.exclusions_to_confirm, work_package=p.work_package,
            performer=p.performer, make_or_buy_basis=p.make_or_buy_basis, created_by=c.user,
        )  # fmt: skip
        c.record("scope", "trade_package", p.package_id, p.package_id)
    names = set(packages.values_list("package_id", flat=True))
    invited = SubInvitation.objects.filter(bid=c.source, package__in=names)
    for inv in invited.order_by("package", "invitation_id"):
        c.record("scope", "distribution", inv.package, inv.invitation_id, vendor=inv.vendor,
                 contact=inv.contact, method=inv.method,
                 outreach_category=inv.outreach_category)  # fmt: skip


def _assignments(c: _Copy, exclusions: set[str]) -> None:
    """Scope assignments (performers) of the chosen version, after the exclusions."""
    rows = ScopeAssignment.objects.filter(bid=c.source, version=c.version).order_by("item_id")
    for a in rows:
        performer, exclusion_id = a.performer, None
        if performer == "Excluded" and a.exclusion_id in exclusions:
            exclusion_id = a.exclusion_id
        elif performer in ("Excluded", "Allowance"):
            performer = "Unknown"
        new_id = str(c.item("scope", a.item_id))
        ScopeAssignment.objects.create(
            bid=c.new, version=c.new_version, item_id=new_id, package_id=a.package_id,
            performer=performer, furnish=a.furnish, install=a.install, test=a.test,
            warrant=a.warrant, exclusion_id=exclusion_id, basis=a.basis,
            split_explanation=a.split_explanation, created_by=c.user,
        )  # fmt: skip
        c.record("scope", "scope_assignment", new_id, a.item_id)


def _estimate(c: _Copy) -> None:
    """T5 lines without quantities and T6 lines with percentages (7.3c)."""
    for line in EstimateLine.objects.filter(bid=c.source).order_by("item_id"):
        new_id = str(c.item("estimate", line.item_id))  # a T5 line always has an item
        texts = {
            "description": line.description,
            "cost_code": line.cost_code,
            "crew_id": line.crew_id,
            "prod_basis": line.prod_basis,
            "wage_class": line.wage_class,
            "marker": Marker.NOT_VERIFIED.value,
        }
        rate: Tracked = getattr(line, "prod_rate")  # noqa: B009 (TrackedField property)
        inputs = estimate.LineInputs(
            quantity_source="Calculated", prod_rate=c.copied(rate), unit=line.unit, texts=texts
        )
        estimate.save_line(c.new, new_id, inputs, by=c.user)
        c.record("estimate", "estimate_line", new_id, line.item_id)
    for m in Markup.objects.filter(bid=c.source).order_by("markup_id"):
        row = Markup(
            bid=c.new, markup_id=m.markup_id, category=m.category, basis=m.basis,
            applies_to=m.applies_to, duration_unit=m.duration_unit,
            on_cost_or_margin=m.on_cost_or_margin, base_from=m.base_from, created_by=c.user,
        )  # fmt: skip
        source_rate: Tracked = getattr(m, "rate")  # noqa: B009
        rate = c.copied(source_rate) if m.basis == "% of Cost" else _unknown()
        setattr(row, "rate", rate)  # noqa: B010 (TrackedField property)
        setattr(row, "base_amount", _unknown())  # noqa: B010
        setattr(row, "duration", _unknown())  # noqa: B010
        markups.prepare(row)
        row.save()
        c.record("estimate", "markup", m.markup_id, m.markup_id)


def _wording(c: _Copy) -> set[str]:
    """Exclusions and qualification text as drafts (7.3c); returns the exclusion IDs."""
    copied: set[str] = set()
    for e in Exclusion.objects.filter(bid=c.source).order_by("exclusion_id"):
        Exclusion.objects.create(
            bid=c.new, exclusion_id=e.exclusion_id, version=c.new_version,
            item_id=c.item("wording", e.item_id), description=e.description, reason=e.reason,
            owner=e.owner, disclosed_in_package=e.disclosed_in_package, created_by=c.user,
        )  # fmt: skip
        c.record("wording", "exclusion", e.exclusion_id, e.exclusion_id)
        copied.add(e.exclusion_id)
    primes = {p.prime_name: p for p in c.new.primes.all()}
    quals = Qualification.objects.filter(bid=c.source, version=c.version).select_related(
        "bid_prime"
    )
    for q in quals.order_by("qual_id"):
        prime = primes.get(q.bid_prime.prime_name) if q.bid_prime else None
        Qualification.objects.create(
            bid=c.new, version=c.new_version, qual_id=q.qual_id, kind=q.kind, text=q.text,
            applies_to=q.applies_to, bid_prime=prime, permitted_req_id=None,
            disclosed=q.disclosed, created_by=c.user,
        )  # fmt: skip
        c.record("wording", "qualification", q.qual_id, q.qual_id)
    return copied


def _risk(c: _Copy) -> None:
    """T9 rows as open rows to review: no probability, cost or decision (7.3c)."""
    for r in Risk.objects.filter(bid=c.source).order_by("risk_id"):
        row = Risk(
            bid=c.new, version=c.new_version, risk_id=r.risk_id, description=r.description,
            category=r.category, work_package=r.work_package, basis=r.basis, owner=c.user,
            treatment="", material="Unknown", status=OPEN, created_by=c.user,
        )  # fmt: skip
        for name in ("low", "likely", "high", "carried"):
            setattr(row, name, _unknown())
        row.save()
        c.record("risk", "risk", r.risk_id, r.risk_id)
        links = RiskItem.objects.filter(bid=c.source, risk_id=r.risk_id).order_by("item_id")
        for link in links:
            new_id = str(c.item("risk", link.item_id))
            RiskItem.objects.create(bid=c.new, risk_id=r.risk_id, item_id=new_id,
                                    created_by=c.user)  # fmt: skip


def copy_groups(
    user: User, version: BidVersion, new: Bid, groups: tuple[str, ...]
) -> dict[str, int]:
    """Copy the ticked scope, estimate, wording and risk groups of a past bid version into
    the new bid (7.3c). Call inside copyfrom.start_copy's transaction, after its access
    and marking checks. Returns the number of rows copied per table."""
    source = Bid.objects.get(pk=version.bid_id)
    new_version = new.versions.order_by("seq")[0]  # start_bid made version 1
    stamp = f"CopiedFromBid {source.bid_no} v{version.seq} {timezone.localdate().isoformat()}"
    c = _Copy(user, source, version, new, new_version, stamp)
    with transaction.atomic(), audit_context(person=str(user.pk), source="user"):
        if "scope" in groups:
            _scope(c)
        if "estimate" in groups:
            _estimate(c)  # before the assignments: a Service quote item's T5 check
        exclusions = _wording(c) if "wording" in groups else set()
        if "scope" in groups:
            _assignments(c, exclusions)
        if "risk" in groups:
            _risk(c)
    return c.counts


def copied_rows(bid: Bid, table: str | None = None) -> list[CopiedRow]:
    """The copied_row records of a new bid (7.3c provenance), in copy order."""
    rows = CopiedRow.objects.filter(bid=bid)
    if table is not None:
        rows = rows.filter(table=table)
    return list(rows.order_by("created_at", "row_id"))


def unconfirmed(bid: Bid) -> list[CopiedRow]:
    """Copied rows still Not verified: no person has confirmed them yet (4D.2)."""
    return [r for r in copied_rows(bid) if r.confirmed_at is None and r.table != "item"]


class ConfirmRefused(Exception):
    """A copied row cannot be confirmed: not on the bid team, not a copied row of this
    bid, or already confirmed."""


def confirm(user: User, bid: Bid, row_id: str) -> CopiedRow:
    """A person confirms one copied value (4D.2 "Not verified until a person confirms
    it"; 7.3c). Sets confirmed_by / confirmed_at; the change log records the save.

    TODO(design): 7.3c "on the step that uses them": no step is named per group, so
    the bid's "Copied values to confirm" page holds the action. The T5 row marker and the
    production rate's Not verified marker stay until the line is edited in the estimate
    grid; an edit there is not yet counted as a confirmation.
    """
    if user.pk not in {u.pk for u in team_people(bid)}:
        raise ConfirmRefused("only the bid team may confirm copied values")
    row = next((r for r in unconfirmed(bid) if str(r.row_id) == row_id), None)
    if row is None:
        raise ConfirmRefused("not a copied value of this bid still to confirm")
    row.confirmed_by = user
    row.confirmed_at = timezone.now()
    row.updated_by = user
    with audit_context(person=str(user.pk), source="user"):
        row.save()
    return row
