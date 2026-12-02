"""B55b: design 7.4g §6 plug numbers, gate G-13 (4D.5) and release check 16 (AT-ROM5,
AT-ROM6, AT-ROM7 plug part, AT-ROM8, AT-ROM9; SAMPLE data only).

The SAMPLE bid is B54a's `_sample` (B24a's T5 line MP-EST-0001) with MP-EST-0001 moved to
the sub's package PK-SUB, so its T5 line carries the plug. Company threshold tiers and ROM
settings are approved before bid start, so the bid-start snapshot holds them (4D.6):
tier 1 below 10 000 → Pricing Approver, tier 2 from 10 000 → Authorized Official.
"""

from __future__ import annotations

import io
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from test_b17c2b_typed_snapshots import UNIT
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import _item, _t
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b55a_rom import _bid_input, _settle

from app.core import thresholds
from app.core.models import ItemOrigin
from app.estimating import (
    acceptance,
    estimate,
    evaluation,
    grids,
    release,
    romplug,
    scope,
    workbook,
)
from app.estimating import romestimate as r
from app.estimating.grids import GridInputError
from app.estimating.models import (
    Bid,
    CalendarEvent,
    EstimateLine,
    QuoteLevel,
    Risk,
    RomEstimate,
    RomLine,
    RomPlug,
    RomPlugApproval,
    StepDefinition,
)
from app.estimating.rawdata import export_raw_data
from app.rules.status import BidStatus
from app.rules.tracked import Marker, Tracked

pytestmark = pytest.mark.django_db

TRADE = "SAMPLE Insulation"
PA, AO = "Pricing Approver", "Authorized Official"
SOURCE = "SAMPLE supplier budget call"  # the ROM line's rate source (internal only)
DEADLINE = date(2027, 1, 15)


@pytest.fixture
def takeoff() -> Iterator[dict[str, Tracked]]:
    found: dict[str, Tracked] = {}
    estimate.register_quantity_lookup(lambda bid, item_id: (found[item_id], "LF"))
    yield found
    estimate.register_quantity_lookup(None)


def _tiers(team: Team) -> None:
    data = {"lower_1": "0", "upper_1": "10000", "approver_1": PA,
            "lower_2": "10000", "upper_2": "", "approver_2": AO}  # fmt: skip
    asked = thresholds.request_tiers(team.admin, UNIT, thresholds.tiers_from_form(data), "SAMPLE")
    thresholds.approve(team.compliance, asked.pk)


def _bid(team: Team, bid_no: str, *, tiers: bool = True) -> Bid:
    from test_b54a_scope import _sample

    _settle(team, pct="0")
    if tiers:
        _tiers(team)
    bid = _sample(team, bid_no)
    scope.assign(bid, "MP-EST-0001", "Subcontract", by=team.estimator, package_id="PK-SUB")
    return bid


def _cutoff(bid: Bid, team: Team, when: datetime | None) -> None:
    row = CalendarEvent(
        bid=bid, event_id="EV-QC", event="Quote Cutoff", due_tz="America/New_York",
        due_date=when.date() if when else None, due_time=when.time() if when else None,
        created_by=team.estimator,
    )  # fmt: skip
    setattr(row, "lead_days", Tracked.unknown("SAMPLE not given"))  # noqa: B010
    row.save()


def _plug_rom(bid: Bid, team: Team, likely: str = "10000", high: str = "12000") -> RomEstimate:
    budget = _bid_input("9000", likely, high)
    return r.build_r3(bid, "PK-SUB", budget, purpose="Plug", basis="SAMPLE plug basis",
                      by=team.estimator, ohp_trade=TRADE)  # fmt: skip


def _use(rom: RomEstimate, team: Team, risk_id: str = "RK-PLUG-1") -> RomPlug:
    return romplug.use_as_plug(rom, by=team.estimator, item_id="MP-EST-0001", risk_id=risk_id,
                               risk_owner=team.estimator, open_item_owner=team.lead,
                               deadline=DEADLINE)  # fmt: skip


def _step7(bid: Bid) -> acceptance.TestResult:
    return acceptance.run(bid, StepDefinition.objects.get(number=7))


def _past() -> datetime:
    return datetime.now() - timedelta(days=2)  # noqa: DTZ005 (a SAMPLE local date and time)


def test_at_rom5_plug_gate(team: Team) -> None:
    """AT-ROM5: no plug before the quote cutoff without the Bid Manager's record; a plug
    cannot reach price approval (step 7, G-13) without a Pricing Approver record (and the
    tier approver for a material amount, 5.4), a risk row and an open item."""
    # A bid started before any threshold tiers: materiality Unknown holds a plug (5.4, G-1).
    other = _bid(team, "SAMPLE-B55b-5b", tiers=False)
    _cutoff(other, team, _past())
    plug = _use(_plug_rom(other, team, "5000", "6000"), team)
    romplug.approve(plug, by=team.pricing, file_id=str(_file(other, "SAMPLE.pdf", team.pricing).pk))
    unknown = "materiality Unknown: no approval threshold tiers on the bid (5.4, G-1)"
    assert romplug.problems(other) == [f"plug {plug.rom_id}: {unknown}"]

    bid = _bid(team, "SAMPLE-B55b-5")
    file = _file(bid, "SAMPLE plug approval.pdf", team.estimator)
    rom = _plug_rom(bid, team)
    with pytest.raises(GridInputError, match="Bid Manager"):
        _use(rom, team)  # no T3 cutoff: Unknown, not passed
    _cutoff(bid, team, datetime.now() + timedelta(days=3))  # noqa: DTZ005
    with pytest.raises(GridInputError, match="Bid Manager"):
        _use(rom, team)
    with pytest.raises(GridInputError):  # only the bid's Bid Manager allows it early
        romplug.approve_early(rom, by=team.estimator, file_id=str(file.pk))
    romplug.approve_early(rom, by=team.manager, file_id=str(file.pk))
    with pytest.raises(GridInputError):  # the estimator accepts no Plug ROM by hand
        r.accept(rom, by=team.estimator)
    plug = _use(rom, team)

    risk = Risk.objects.get(bid=bid, risk_id="RK-PLUG-1")
    high: Tracked = getattr(risk, "high")  # noqa: B009
    assert high.value == Decimal("2000") and risk.owner == team.estimator  # high − likely
    assert getattr(risk, "likely").marker is Marker.UNKNOWN  # noqa: B009
    assert (plug.open_item, plug.open_item_owner, plug.open_item_deadline) == (
        "quote needed",
        team.lead,
        DEADLINE,
    )
    rom.refresh_from_db()
    assert rom.evidence_class == "Judgment" and rom.status == "Draft"

    # Held: G-13 holds READY and step 7 (price approval) until every record exists.
    wanted = [
        f"plug {rom.rom_id}: no {d} approval record for its current figures" for d in (AO, PA)
    ]
    assert romplug.problems(bid) == wanted
    held = _step7(bid)
    assert held.outcome is acceptance.Outcome.FAILED and f"G-13: {wanted[1]}" in held.reasons
    gates = {line.check_id: line for line in evaluation.evaluation_for(bid).gates}
    assert gates["G-13"].outcome != "Passed"

    with pytest.raises(GridInputError):  # the estimator is not an approver
        romplug.approve(plug, by=team.estimator, file_id=str(file.pk))
    romplug.approve(plug, by=team.pricing, file_id=str(file.pk))
    assert romplug.problems(bid) == wanted[:1]  # 10 000 is tier 2: the Authorized Official
    with pytest.raises(GridInputError):  # once per figure
        romplug.approve(plug, by=team.pricing, file_id=str(file.pk))
    romplug.approve(plug, by=team.official, file_id=str(file.pk))
    assert romplug.problems(bid) == [] and romplug.gate(bid).outcome is acceptance.Outcome.PASSED
    rom.refresh_from_db()
    pa = RomPlugApproval.objects.get(bid=bid, rom_id=rom.rom_id, designation=PA)
    assert rom.status == "Accepted" and rom.approval_id == str(pa.approval_id)
    assert "G-13" not in " ".join(_step7(bid).reasons)


def test_at_rom6_plug_not_a_quote(team: Team) -> None:
    """AT-ROM6: a plug never appears as a quotation in T7 (no quote row; its T5 sub_cost is a
    Not verified plug with no T7 link); after award its evidence type is "Budgetary
    estimate, with basis" (Purchasing §9)."""
    bid = _bid(team, "SAMPLE-B55b-6")
    _cutoff(bid, team, _past())
    plug = _use(_plug_rom(bid, team, "8000", "9000"), team)
    assert not QuoteLevel.objects.filter(bid=bid).exists()
    line = EstimateLine.objects.get(bid=bid, item_id="MP-EST-0001")
    sub: Tracked = getattr(line, "sub_cost")  # noqa: B009
    assert (sub.value, sub.marker, line.sub_level_id) == (Decimal("8000"), Marker.NOT_VERIFIED, "")
    assert "not a quotation" in (sub.source_ref or "")
    assert getattr(line, "labor_cost").value == Decimal("3900")  # noqa: B009 (kept)
    rows = grids.GRIDS["quotes"].of(bid)
    assert not rows.exists()

    assert romplug.evidence_type(plug) is None  # not carried into Purchasing before award
    bid.status = BidStatus.AWARDED.value
    bid.save()
    assert romplug.evidence_type(plug) == "Budgetary estimate, with basis"


def test_at_rom7_stale_rom_is_no_plug(team: Team, takeoff: dict[str, Tracked]) -> None:
    """AT-ROM7 (plug part): changing a takeoff quantity marks the ROM stale and blocks its
    use as a plug until recomputed; a recomputed plug needs a new approval for its figure."""
    bid = _bid(team, "SAMPLE-B55b-7")
    _cutoff(bid, team, _past())
    _item(bid, team, "MP-0001", ItemOrigin.TAKEOFF)
    takeoff["MP-0001"] = _t("100", src="SAMPLE T4")
    hist = r.history([_t("10"), _t("12")], "SAMPLE history H-1, H-2", date(2026, 11, 20))
    rom = r.build_r1(bid, "PK-SUB", [r.LineSpec("Material", hist, "MP-0001", "Takeoff")],
                     purpose="Plug", basis="SAMPLE takeoff", by=team.estimator,
                     ohp_trade=TRADE)  # fmt: skip
    takeoff["MP-0001"] = _t("150", src="SAMPLE T4 rev B")
    with pytest.raises(GridInputError, match="Stale"):
        _use(rom, team)
    r.recompute(rom, by=team.estimator)
    plug = _use(rom, team)
    file = _file(bid, "SAMPLE plug approval.pdf", team.pricing)
    romplug.approve(plug, by=team.pricing, file_id=str(file.pk))  # 1650: tier 1
    assert romplug.problems(bid) == []

    takeoff["MP-0001"] = _t("200", src="SAMPLE T4 rev C")
    with pytest.raises(GridInputError, match="Stale"):
        romplug.approve(plug, by=team.pricing, file_id=str(file.pk))
    r.recompute(rom, by=team.estimator)  # 2200: the earlier approval was for 1650
    assert romplug.problems(bid) == [
        f"plug {rom.rom_id}: no {PA} approval record for its current figures"
    ]
    assert romplug.hidden_as_quote(bid)  # T5 still carries 1650
    romplug.carry_again(plug, by=team.estimator)
    romplug.approve(plug, by=team.pricing, file_id=str(file.pk))
    assert romplug.problems(bid) == [] and romplug.hidden_as_quote(bid) == []


def _cells(data: bytes) -> tuple[list[str], str]:
    book = load_workbook(io.BytesIO(data), read_only=True)
    text = [str(c) for ws in book.worksheets for row in ws.iter_rows(values_only=True) for c in row]
    return book.sheetnames, "\n".join(text)


def test_at_rom8_rom_lines_internal_only(team: Team) -> None:
    """AT-ROM8: ROM lines never appear in a buyer package (T11), scope letter or export:
    no grid shows rom_estimate, rom_line or rom_plug, and the estimate workbook and the
    Bid Raw Data export carry no ROM line. (The scope letter output, B63, is not built.)"""
    bid = _bid(team, "SAMPLE-B55b-8")
    _cutoff(bid, team, _past())
    rom = _plug_rom(bid, team)
    _use(rom, team)
    assert RomLine.objects.filter(bid=bid).exists()
    internal = {RomEstimate, RomLine, RomPlug, RomPlugApproval}
    assert not [g.key for g in grids.GRIDS.values() if g.model in internal]
    assert not [g for g in workbook.workbook_grids() if g.model in internal]
    for data in (workbook.export_workbook(bid, "sample"), export_raw_data(bid, "sample")):
        names, text = _cells(data)
        assert not [n for n in names if "ROM" in n.upper()]
        assert SOURCE not in text and "Sub OH&P" not in text and "R3 Budget" not in text


def test_at_rom9_release_check_16(team: Team) -> None:
    """AT-ROM9: a bid with an unapproved plug fails release check 16 (automatic part: a
    T12 Pass is refused); a plug hidden as a quote fails it too."""
    bid = _bid(team, "SAMPLE-B55b-9")
    _cutoff(bid, team, _past())
    file = _file(bid, "SAMPLE release evidence.pdf", team.estimator)
    assert romplug.check16(bid).outcome is acceptance.Outcome.PASSED  # no plug
    plug = _use(_plug_rom(bid, team, "4000", "5000"), team)
    assert romplug.check16(bid).outcome is acceptance.Outcome.FAILED
    with pytest.raises(GridInputError):
        release.record_check(bid, "16", result="Pass", by=team.estimator, evidence=file)

    romplug.approve(plug, by=team.pricing, file_id=str(file.pk))
    assert romplug.check16(bid).outcome is acceptance.Outcome.PASSED
    release.record_check(bid, "16", result="Pass", by=team.estimator, evidence=file)

    # The plug's T5 line linked to a T7 quote is a plug hidden as a quote.
    line = EstimateLine.objects.get(bid=bid, item_id="MP-EST-0001")
    line.sub_level_id = "LV-HIDDEN"
    line.save()
    assert romplug.check16(bid).reasons == (
        f"plug {plug.rom_id}: T5 MP-EST-0001 is linked to T7 quote LV-HIDDEN",
    )
