"""B55a: design 7.4g independent package estimates (ROM), estimate classes, ranges, the
quote-vs-ROM flag and staleness (AT-ROM2, AT-ROM3, AT-ROM4, AT-ROM7 stale part, AT-ROM10;
SAMPLE data only).

The SAMPLE bid is B54a's `_sample` (B24a's priced T5 line MP-EST-0001: 120 LF, 2 LF per
labor-hour, SAMPLE card 40 + 10 at 30 % burden, material 12.5 per LF) with packages PK-MECH
and PK-SUB. Company ROM settings are approved before bid start so the bid-start snapshot
holds them (4D.6).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import _item, _t
from test_b21a_markups import WAGE
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b22_quotes import _quote
from test_b54a_scope import _sample

from app.core import rom as company_rom
from app.core.models import ItemOrigin
from app.estimating import estimate, grids, scopeterms, steps
from app.estimating import romestimate as r
from app.estimating.grids import GridInputError
from app.estimating.models import Bid, EstimateLine, QuoteLevel, RomEstimate, RomLine
from app.rules.tracked import Marker, Tracked

pytestmark = pytest.mark.django_db

R1, R2, R3 = "R1 Quantity-based", "R2 Unit-cost from history", "R3 Budget allowance"
TRADE = "SAMPLE Insulation"
WD = "SAMPLE-WD-1 Mod 0"
ASOF = date(2026, 11, 20)


@pytest.fixture
def takeoff() -> Iterator[dict[str, Tracked]]:
    """A SAMPLE T4 quantity lookup (the takeoff block registers the real one)."""
    found: dict[str, Tracked] = {}
    estimate.register_quantity_lookup(lambda bid, item_id: (found[item_id], "LF"))
    yield found
    estimate.register_quantity_lookup(None)


def _settle(team: Team, *, mapped: str = "", pct: str = "") -> None:
    """Approve SAMPLE company ROM settings (PD-11 is protected: a second person approves)."""
    if mapped:
        asked = company_rom.ask_band(team.admin, R1, mapped, "", "", "SAMPLE mapping")
        company_rom.approve(team.compliance, "band", asked.pk)
    if pct:
        asked = company_rom.ask_allowance(team.admin, TRADE, pct, "SAMPLE allowance")
        company_rom.approve(team.compliance, "allowance", asked.pk)


def _select(bid: Bid, team: Team, level_id: str, file_id: int, **kw: str) -> QuoteLevel:
    """Edit a SAMPLE T7 row on the grid (as B22's _quote, with the same quote values) to
    select it, so the T7 prepare hook and its selection guard run."""
    data = {"level_id": level_id, "bidder": "SAMPLE Mech Supply", "as_of": "2026-11-20",
            "original_amount": "10000", "original_attachment": str(file_id),
            "freight": "Known zero: SAMPLE FOB jobsite", "tax": "500",
            "bond": "Not applicable: SAMPLE no bond required", "work_package": "PK-SUB",
            "selected": "Y"} | kw  # fmt: skip
    row = QuoteLevel.objects.get(bid=bid, level_id=level_id)
    saved: QuoteLevel = grids.save_row(grids.GRIDS["quotes"], bid, team.estimator, data, row)
    return saved


def _v(row: object, name: str) -> Tracked:
    t: Tracked = getattr(row, name)
    return t


def _lines(rom: RomEstimate) -> list[RomLine]:
    return r.lines(rom)


def _calc(qty: str) -> Tracked:
    return _t(qty, src="SAMPLE formula: 4 runs x 30 LF, sheet M-101")


def _bid_input(low: str, likely: str, high: str) -> r.RateInput:
    return r.bid_input(_t(low), _t(likely), _t(high), "SAMPLE supplier budget call", ASOF)


def _labor(bid: Bid, prod: Tracked) -> r.LineSpec:
    rate = r.rate_card(bid, WAGE, WD)
    return r.LineSpec("Labor", rate, "MP-EST-0001", "Calculated", _calc("120"), "LF", prod)


def _r3(bid: Bid, team: Team, low: str, likely: str, high: str) -> RomEstimate:
    return r.build_r3(bid, "PK-SUB", _bid_input(low, likely, high), purpose="Pre-quote",
                      basis="SAMPLE budget basis", by=team.estimator, ohp_trade=TRADE)  # fmt: skip


def test_at_rom2_formulas(team: Team) -> None:
    """AT-ROM2: ROM labor hours, labor cost and totals use the T5 formulas; a missing input
    gives Unknown (and a line with no rate source is Unknown, AT-ROM1)."""
    _settle(team, pct="10")
    bid = _sample(team, "SAMPLE-B55-2")
    material = r.LineSpec("Material", _bid_input("11", "12.5", "14"), "MP-EST-0001",
                          "Calculated", _calc("120"), "LF")  # fmt: skip
    rom = r.build_r1(bid, "PK-SUB", [_labor(bid, _t("2")), material], purpose="Pre-quote",
                     basis="SAMPLE card", by=team.estimator, ohp_trade=TRADE)  # fmt: skip
    t5 = EstimateLine.objects.get(bid=bid, item_id="MP-EST-0001")
    labor, mat, ohp = _lines(rom)
    assert rom.rom_class == R1 and rom.evidence_class == "Judgment" and rom.status == "Draft"
    assert _v(labor, "labor_hours").value == _v(t5, "labor_hours").value == Decimal("60")
    assert _v(labor, "amount_likely").value == _v(t5, "labor_cost").value == Decimal("3900")
    assert labor.rate_reference == WAGE and labor.confidence == "High"
    assert _v(labor, "unit_cost_likely").source_ref == "Company rate card – SAMPLE card"
    assert _v(mat, "amount_likely").value == _v(t5, "mat_cost").value == Decimal("1500")
    assert (_v(mat, "amount_low").value, _v(mat, "amount_high").value) == (
        Decimal(1320),
        Decimal(1680),
    )
    assert ohp.cost_kind == "Sub OH&P" and _v(ohp, "amount_likely").value == Decimal("540")
    assert _v(rom, "total_likely").value == Decimal("5940")
    assert (_v(rom, "total_low").value, _v(rom, "total_high").value) == (
        Decimal(5742),
        Decimal(6138),
    )

    # A missing production rate and a line with no rate source: Unknown, never zero.
    unpriced = r.LineSpec("Equipment", r.no_rate(), "MP-EST-0001", "Calculated", _calc("8"))
    rom = r.build_r1(bid, "PK-SUB", [_labor(bid, Tracked.unknown("SAMPLE not given")), material,
                     unpriced], purpose="Pre-quote", basis="SAMPLE", by=team.estimator,
                     ohp_trade=TRADE)  # fmt: skip
    labor, _, equip, ohp = _lines(rom)
    assert _v(labor, "labor_hours").marker is Marker.UNKNOWN
    assert _v(labor, "amount_likely").marker is Marker.UNKNOWN
    assert _v(equip, "amount_likely").marker is Marker.UNKNOWN and equip.rate_source_kind is None
    assert _v(ohp, "amount_likely").marker is Marker.UNKNOWN
    assert _v(rom, "total_likely").marker is Marker.UNKNOWN and rom.evidence_class == "Open item"
    likely = r.totals(rom)["likely"]
    assert (likely.known_subtotal, likely.unknown_count) == (Decimal("1500"), 3)

    # No trade (or none in the bid-start snapshot): the Sub OH&P line stays Unknown.
    rom = r.build_r1(bid, "PK-SUB", [_labor(bid, _t("2"))], purpose="Benchmark",
                     basis="SAMPLE", by=team.estimator)  # fmt: skip
    assert _v(_lines(rom)[-1], "amount_likely").marker is Marker.UNKNOWN
    assert rom.evidence_class == "Open item"


def test_at_rom3_range(team: Team) -> None:
    """AT-ROM3: low / likely / high come from the rate sources; an R2 range with fewer
    than two history records is Unknown; the class follows from what the ROM is built on."""
    _settle(team, pct="0")
    bid = _sample(team, "SAMPLE-B55-3")
    records = [_t("10"), _t("15"), _t("12")]
    hist = r.history(records, "SAMPLE history H-1, H-2, H-3", ASOF)
    line = r.LineSpec("Material", hist, "MP-EST-0001", "Calculated", _calc("100"), "LF")
    card = _labor(bid, _t("2"))
    rom = r.build_r1(bid, "PK-SUB", [line, card], purpose="Pre-quote", basis="SAMPLE",
                     by=team.estimator, ohp_trade=TRADE)  # fmt: skip
    mat, labor, ohp = _lines(rom)
    assert [_v(mat, f"amount_{n}").value for n in r.AMOUNTS] == [1000, 1200, 1500]
    assert mat.history_count == 3 and mat.confidence == "High"
    assert [_v(labor, f"amount_{n}").value for n in r.AMOUNTS] == [3900, 3900, 3900]
    assert _v(ohp, "amount_likely").value == 0  # a 0 % allowance: Known zero in, 0 out
    assert rom.evidence_class == "Calculation"
    assert [_v(rom, f"total_{n}").value for n in r.AMOUNTS] == [4900, 5100, 5400]

    one = r.history([_t("20")], "SAMPLE history H-9", ASOF)
    driver = r.LineSpec("Other", one, "MP-EST-0001", "Calculated", _calc("100"), "LF")
    rom = r.build_r2(bid, "PK-SUB", driver, purpose="Pre-quote", basis="SAMPLE $/LF",
                     by=team.estimator, ohp_trade=TRADE)  # fmt: skip
    assert rom.rom_class == R2 and _lines(rom)[0].confidence == "Medium"
    assert _v(rom, "total_likely").value == Decimal("2000")
    assert _v(rom, "total_low").marker is Marker.UNKNOWN
    assert _v(rom, "total_high").marker is Marker.UNKNOWN

    two = r.history([_t("18"), _t("22")], "SAMPLE history H-7, H-8", ASOF)
    driver = r.LineSpec("Other", two, "MP-EST-0001", "Calculated", _calc("100"), "LF")
    rom = r.build_r2(bid, "PK-SUB", driver, purpose="Pre-quote", basis="SAMPLE $/LF",
                     by=team.estimator, ohp_trade=TRADE)  # fmt: skip
    assert [_v(rom, f"total_{n}").value for n in r.AMOUNTS] == [1800, 2000, 2200]

    rom = _r3(bid, team, "9000", "10000", "12000")
    assert rom.rom_class == R3 and rom.evidence_class == "Judgment"
    assert [_v(rom, f"total_{n}").value for n in r.AMOUNTS] == [9000, 10000, 12000]
    with pytest.raises(GridInputError):  # R2 is history × a driving quantity, nothing else
        r.build_r2(bid, "PK-SUB", card, purpose="Pre-quote", basis="x", by=team.estimator)
    with pytest.raises(GridInputError):  # a bid-time rate needs its source
        r.bid_input(_t("1"), _t("2"), _t("3"), " ", ASOF)


def test_at_rom4_quote_flag(team: Team) -> None:
    """AT-ROM4: a quote below the ROM low is flagged "possible missing scope"; selecting it
    requires a reason. With no Accepted ROM there is no check."""
    _settle(team, pct="0")
    bid = _sample(team, "SAMPLE-B55-4")
    quote_file = _file(bid, "SAMPLE quote LV-001.pdf", team.estimator)
    _quote(bid, team, "LV-001", quote_file.pk, work_package="PK-SUB")  # leveled 10500
    row = QuoteLevel.objects.get(bid=bid, level_id="LV-001")
    assert r.quote_check(row).flag == r.NO_CHECK

    rom = _r3(bid, team, "12000", "14000", "16000")
    assert r.quote_check(row).flag == r.NO_CHECK  # a Draft ROM is not compared
    r.accept(rom, by=team.estimator)
    check = r.quote_check(row)
    assert check.flag == r.BELOW and check.message == "possible missing scope – check exclusions"
    assert check.rom_id == rom.rom_id and check.variance.value == Decimal("-0.25")

    with pytest.raises(GridInputError) as refused:
        _select(bid, team, "LV-001", quote_file.pk)
    assert "possible missing scope" in refused.value.errors["selection_reason"]
    _select(bid, team, "LV-001", quote_file.pk,
            selection_reason="SAMPLE scope confirmed by phone; exclusions checked")  # fmt: skip
    assert QuoteLevel.objects.get(bid=bid, level_id="LV-001").selected is True

    _quote(bid, team, "LV-002", quote_file.pk, work_package="PK-SUB", original_amount="13500",
           selected="Y")  # fmt: skip  # leveled 14000: within range, no reason needed
    assert r.quote_check(QuoteLevel.objects.get(bid=bid, level_id="LV-002")).flag == r.WITHIN
    _quote(bid, team, "LV-003", quote_file.pk, work_package="PK-SUB", original_amount="20000")
    high = r.quote_check(QuoteLevel.objects.get(bid=bid, level_id="LV-003"))
    assert high.flag == r.ABOVE and high.message == "check scope or premium"

    newer = _r3(bid, team, "9000", "10000", "11000")
    r.accept(newer, by=team.estimator)
    rom.refresh_from_db()
    assert rom.status == "Superseded" and r.quote_check(row).flag == r.WITHIN


def test_at_rom7_changed_takeoff_marks_rom_stale(
    team: Team, takeoff: dict[str, Tracked], monkeypatch: pytest.MonkeyPatch
) -> None:
    """AT-ROM7 (stale part; the plug block is B55b): changing a takeoff quantity or the
    package's revision marks the ROM stale; the quote comparison shows stale and the ROM
    cannot be accepted until it is recomputed."""
    _settle(team, pct="0")
    bid = _sample(team, "SAMPLE-B55-7")
    _item(bid, team, "MP-0001", ItemOrigin.TAKEOFF)
    takeoff["MP-0001"] = _t("100", src="SAMPLE T4")
    hist = r.history([_t("10"), _t("12")], "SAMPLE history H-1, H-2", ASOF)
    spec = r.LineSpec("Material", hist, "MP-0001", "Takeoff")
    rom = r.build_r1(bid, "PK-SUB", [spec], purpose="Pre-quote", basis="SAMPLE takeoff",
                     by=team.estimator, ohp_trade=TRADE)  # fmt: skip
    r.accept(rom, by=team.estimator)
    assert r.status(rom) == "Accepted" and _v(rom, "total_likely").value == Decimal("1100")
    quote_file = _file(bid, "SAMPLE quote LV-001.pdf", team.estimator)
    _quote(bid, team, "LV-001", quote_file.pk, work_package="PK-SUB", original_amount="600")
    row = QuoteLevel.objects.get(bid=bid, level_id="LV-001")  # leveled 1100
    assert r.quote_check(row).flag == r.WITHIN

    takeoff["MP-0001"] = _t("150", src="SAMPLE T4 rev B")
    assert r.status(rom) == "Stale"
    assert r.stale_reasons(rom) == ["takeoff quantity of MP-0001 changed"]
    assert r.quote_check(row).flag == r.STALE
    r.recompute(rom, by=team.estimator)
    assert r.status(rom) == "Draft" and _v(rom, "total_likely").value == Decimal("1650")
    r.accept(rom, by=team.estimator)
    assert r.quote_check(row).flag == r.BELOW

    monkeypatch.setitem(steps.OUTPUT_PROBES, "preliminary_scope_map", lambda bid: True)
    monkeypatch.setitem(
        steps.OUTPUT_PROBES, "scope_map", lambda bid: False
    )  # B95: only the preliminary one
    scopeterms.issue_revision(bid, "PK-SUB", by=team.estimator)
    assert r.status(rom) == "Stale" and r.stale_reasons(rom) == [
        "package PK-SUB has a new revision"
    ]
    with pytest.raises(GridInputError):
        r.accept(r.recompute(rom, by=team.estimator), by=team.outsider)
    r.accept(rom, by=team.estimator)
    assert r.status(rom) == "Accepted" and rom.package_revision == "P1"


def test_at_rom10_estimate_class_shown(team: Team) -> None:
    """AT-ROM10: ROM outputs show the mapped estimate class from the bid-start settings;
    with no mapping set the class reads Unknown."""
    bid = _sample(team, "SAMPLE-B55-10")
    spec = _labor(bid, _t("2"))
    rom = r.build_r1(bid, "PK-SUB", [spec], purpose="Benchmark", basis="SAMPLE",
                     by=team.estimator)  # fmt: skip
    shown = r.output(rom)
    assert shown["class"] == R1 and shown["mapped_class"] == "Unknown"
    assert shown["totals"]["likely"].unknown_count == 1  # the Sub OH&P line, no trade chosen

    _settle(team, mapped="SAMPLE Class 4")
    assert r.output(rom)["mapped_class"] == "Unknown"  # the bid keeps its bid-start snapshot
    later = _sample(team, "SAMPLE-B55-10b")
    rom = r.build_r1(later, "PK-SUB", [_labor(later, _t("2"))], purpose="Benchmark",
                     basis="SAMPLE", by=team.estimator)  # fmt: skip
    assert r.output(rom)["mapped_class"] == "SAMPLE Class 4"
    with pytest.raises(GridInputError):  # only the bid team builds a ROM
        r.build_r1(later, "PK-SUB", [spec], purpose="Benchmark", basis="x", by=team.outsider)
