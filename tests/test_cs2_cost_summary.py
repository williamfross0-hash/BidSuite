"""CS2a: the Cost Summary's calculation (design 7.15.2). Every figure is invented (SAMPLE)."""

from dataclasses import replace
from decimal import Decimal as D

import pytest

from app.estimating import costsummary as cs
from app.rules.contracts import Marker
from app.rules.tracked import Tracked


def n(value: str) -> Tracked:
    return Tracked(D(value), Marker.NONE)


NA = Tracked.not_applicable("SAMPLE: none on this scope")
GAP = Tracked.unknown("SAMPLE gap")
RATES = {
    "Foreman": cs.ClassRates(n("75"), n("26")),
    "Pipe fitter": cs.ClassRates(n("70"), n("24")),
    "Apprentice": cs.ClassRates(n("50"), n("15")),
}
LABOR = cs.LaborInputs(
    hours={"Pipe fitter": n("10000")},
    crews=(cs.Crew("Foreman", n("5")), cs.Crew("Apprentice", n("5"))),
    years=(cs.Year(2026, n("1"), RATES),),
    overtime=n("0.20"), second_shift=n("0.25"), second_shift_rate=n("4"),
    shop=n("0.10"), shop_rate=n("6"),
)  # fmt: skip
PRICE = cs.PriceInputs(
    material=n("500000"), small_tools=n("0.05"), sales_tax=n("0.07"), overhead=n("0.20"),
    profit=n("0.05"), subcontractors=n("200000"), sub_markup=n("0.10"), equipment=n("100000"),
    equipment_markup=n("0.08"),
)  # fmt: skip


def whole(price: Tracked) -> int:
    assert price.value is not None
    return int(price.value.quantize(D(1)))


def test_at_cs2_labor_for_a_scope() -> None:
    """AT-CS2: 14,000 man-hours and $1,034,400, line by line."""
    made = cs.labor(LABOR)
    assert made.man_hours.known_subtotal == 14000 and made.cost.complete
    assert {x.name: (int(x.hours.value or 0), int(x.amount.value or 0)) for x in made.lines} == {
        "Foreman": (2000, 150000), "Foreman overtime premium": (400, 10400),
        "Pipe fitter": (10000, 700000), "Pipe fitter overtime premium": (2000, 48000),
        "Apprentice": (2000, 100000), "Apprentice overtime premium": (400, 6000),
        "Second-shift pay": (3500, 14000), "Shop work": (1000, 6000),
    }  # fmt: skip
    assert made.cost.known_subtotal == D("1034400")


def test_at_cs3_price_for_a_scope() -> None:
    """AT-CS3: a subtotal of $2,375,173 and, with general conditions and bond, $2,550,425."""
    made = cs.price(cs.labor(LABOR).cost.as_tracked(), PRICE)
    amounts = {line.key: whole(line.amount) for line in made.lines}
    assert amounts == {
        "material": 500000, "small_tools": 51720, "sales_tax": 38620, "labor": 1034400,
        "overhead": 324948, "profit": 97484, "subcontractors": 200000, "sub_markup": 20000,
        "equipment": 100000, "equipment_markup": 8000,
    }  # fmt: skip
    assert whole(made.own_work.as_tracked()) == 1624740
    subtotal = made.subtotal.as_tracked()
    bond, price = cs.with_bond(subtotal, n("150000"), n("0.01"))
    assert (whole(subtotal), whole(bond), whole(price.as_tracked())) == (2375173, 25252, 2550425)
    # Totals add the rounded lines, to the cent.
    assert price.known_subtotal == subtotal.value + D("150000") + bond.value  # type: ignore[operator]

    more = cs.price(cs.labor(replace(LABOR, overtime=n("0.30"))).cost.as_tracked(), PRICE)
    _, dearer = cs.with_bond(more.subtotal.as_tracked(), n("150000"), n("0.01"))
    assert whole(dearer.as_tracked()) == 2593595


def test_cs2_a_missing_rate_is_unknown_and_counted_never_zero() -> None:
    rates = {**RATES, "Foreman": cs.ClassRates(GAP, n("26"))}
    del rates["Apprentice"]  # no row at all for that class
    made = cs.labor(replace(LABOR, years=(cs.Year(2026, n("1"), rates),)))
    gaps = [line.name for line in made.lines if line.amount.marker is Marker.UNKNOWN]
    assert gaps == ["Foreman", "Apprentice", "Apprentice overtime premium"]
    assert made.cost.unknown_count == 3 and made.cost.known_subtotal == D("778400")
    priced = cs.price(made.cost.as_tracked(), PRICE)
    assert priced.amount("overhead").marker is Marker.UNKNOWN
    assert not priced.subtotal.complete and priced.subtotal.known_subtotal == D("828000")
    _, price = cs.with_bond(priced.subtotal.as_tracked(), n("150000"), n("0.01"))
    assert not price.complete


def test_cs2_a_rate_marked_not_applicable_never_makes_hours_free() -> None:
    rates = {**RATES, "Foreman": cs.ClassRates(NA, n("26"))}
    made = cs.labor(replace(LABOR, years=(cs.Year(2026, n("1"), rates),)))
    assert made.cost.unknown_count == 1


def test_cs2_what_is_not_on_the_scope_adds_nothing() -> None:
    plain = replace(
        LABOR,
        crews=(cs.Crew("Foreman", NA), cs.Crew("Apprentice", NA)),
        overtime=NA,
        second_shift=NA,
        second_shift_rate=GAP,
        shop=NA,
        shop_rate=GAP,
    )
    made = cs.labor(plain)
    assert made.man_hours.known_subtotal == 10000
    assert made.cost.complete and made.cost.known_subtotal == 700000
    priced = cs.price(n("700000"), replace(PRICE, subcontractors=NA, overhead=NA, profit=NA))
    assert priced.subtotal.complete and priced.amount("sub_markup").marker is Marker.NOT_APPLICABLE


def test_cs2_years_use_their_own_rates_and_add_up_to_100() -> None:
    dearer = {k: cs.ClassRates(r.regular * n("1.1"), r.ot_premium) for k, r in RATES.items()}
    years = (cs.Year(2026, n("0.6"), RATES), cs.Year(2027, n("0.4"), dearer))
    made = cs.labor(replace(LABOR, years=years))
    fitter = [
        (x.year, x.hours.value, x.amount.value) for x in made.lines if x.name == "Pipe fitter"
    ]
    assert fitter == [(2026, D(6000), D(420000)), (2027, D(4000), D(308000))]
    assert made.man_hours.known_subtotal == 14000  # the split adds no hours
    with pytest.raises(cs.SharesRefused, match="100 %"):
        cs.labor(replace(LABOR, years=(cs.Year(2026, n("0.9"), RATES),)))
    with pytest.raises(cs.SharesRefused, match="100 %"):
        cs.labor(replace(LABOR, years=()))
    unknown = cs.labor(replace(LABOR, years=(cs.Year(2026, GAP, RATES),)))
    assert not unknown.cost.complete


def test_cs2_every_line_is_rounded_to_the_cent_before_it_is_added() -> None:
    odd = replace(LABOR, hours={"Pipe fitter": n("100.333")}, crews=(cs.Crew("Foreman", n("3")),))
    made = cs.labor(odd)
    amounts = [x.amount.value for x in made.lines]
    assert all(a == a.quantize(D("0.01")) for a in amounts if a is not None)
    assert made.cost.known_subtotal == D("7023.31") + D("481.60") + D("2508.33") + D("173.91") + D(
        "133.78"
    ) + D("60.20")
    zero = cs.labor(replace(LABOR, crews=(cs.Crew("Foreman", n("0")),)))
    assert zero.man_hours.unknown_count == 1  # one for every 0 workers is no number (5.1)
