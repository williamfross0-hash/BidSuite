"""The Cost Summary's calculation (design 7.15.2; block CS2a). No page, table or price on a bid
uses it yet: CS2b adds the page and CS2c the switch that makes it the bid's price.

Shares and percentages are fractions (0.05 for 5 %). Every line of money is rounded to the cent
where it stands and totals add the rounded lines (7.15.2 rule 9). A missing value makes its own
amount Unknown, and price_lines()' totals keep the known subtotal and the count (5.1).

"Not applicable" on a share, a percentage or an added rate means the line is not there (no
overtime, no second shift, no overhead): the line is Not applicable and adds nothing. On a
labor rate it is never read so: hours with no usable rate stay Unknown.

TODO(design): 7.15.2 rule 9 rounds "on its line" and rule 4 splits hours over years without
saying what a line is then. Here each labor class has a line for each year.
TODO(design): 7.15.3 leaves open whether the bond is always in the total. Here it is, unless its
rate is Not applicable.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.estimating.pricing import product, safe
from app.rules.contracts import Marker
from app.rules.tracked import Total, Tracked, total


class SharesRefused(ValueError):
    """The year shares do not add up to 100 % (7.15.2 rule 4)."""


@dataclass(frozen=True)
class ClassRates:
    regular: Tracked  # the full cost of an hour
    ot_premium: Tracked  # only the extra cost of an overtime hour


@dataclass(frozen=True)
class Year:
    year: int
    share: Tracked
    rates: Mapping[str, ClassRates]  # by labor class; a class left out is Unknown


@dataclass(frozen=True)
class Crew:
    """A class added to the estimated hours: one person for every `per` estimated workers."""

    labor_class: str
    per: Tracked


@dataclass(frozen=True)
class LaborInputs:
    hours: Mapping[str, Tracked]  # estimated hours by labor class
    crews: tuple[Crew, ...]  # foremen and apprentices
    years: tuple[Year, ...]
    overtime: Tracked
    second_shift: Tracked  # share of all hours
    second_shift_rate: Tracked
    shop: Tracked  # share of the estimated hours
    shop_rate: Tracked


@dataclass(frozen=True)
class PriceInputs:
    material: Tracked
    small_tools: Tracked
    sales_tax: Tracked
    overhead: Tracked
    profit: Tracked
    subcontractors: Tracked
    sub_markup: Tracked
    equipment: Tracked  # equipment with other direct cost
    equipment_markup: Tracked


@dataclass(frozen=True)
class LaborLine:
    name: str
    year: int | None
    hours: Tracked
    rate: Tracked
    amount: Tracked


@dataclass(frozen=True)
class Labor:
    lines: tuple[LaborLine, ...]
    man_hours: Total
    cost: Total


@dataclass(frozen=True)
class PriceLine:
    key: str
    rate: Tracked | None
    amount: Tracked


@dataclass(frozen=True)
class Price:
    lines: tuple[PriceLine, ...]
    own_work: Total  # material, small tools, tax and labor
    subtotal: Total

    def amount(self, key: str) -> Tracked:
        return next(line.amount for line in self.lines if line.key == key)


def _part(base: Tracked, *factors: Tracked, what: str) -> Tracked:
    """base × factors, or Not applicable when one of them says the line is not there."""
    for value in (base, *factors):
        if value.marker is Marker.NOT_APPLICABLE:
            return Tracked.not_applicable(value.reason or f"{what}: not applicable")
    return product(base, *factors, what=what)


def _check_shares(years: tuple[Year, ...]) -> None:
    shares = total(y.share for y in years)
    if shares.complete and shares.known_subtotal != 1:
        raise SharesRefused("the shares of the hours in each year must add up to 100 %")


def class_hours(inputs: LaborInputs) -> tuple[dict[str, Tracked], Tracked]:
    """Hours by class with the foremen and apprentices added (rule 1), and the estimated hours."""
    estimated = total(inputs.hours.values()).as_tracked()
    hours = dict(inputs.hours)
    for crew in inputs.crews:
        if crew.per.marker is Marker.NOT_APPLICABLE:
            continue  # none of them on this scope
        added = safe(lambda per=crew.per: estimated / per, f"{crew.labor_class} hours")  # type: ignore[misc]
        have = hours.get(crew.labor_class)
        hours[crew.labor_class] = added if have is None else have + added
    return hours, estimated


def labor(inputs: LaborInputs) -> Labor:
    """Rules 1 to 4: every labor line of a scope, the man-hours and the cost."""
    _check_shares(inputs.years)
    hours, estimated = class_hours(inputs)
    lines: list[LaborLine] = []
    for name, whole in hours.items():
        for year in inputs.years:
            if year.share.marker is Marker.NOT_APPLICABLE:
                continue  # no work in that year
            gap = Tracked.unknown(f"no {year.year} rate for {name}")
            rates = year.rates.get(name, ClassRates(gap, gap))
            part = product(whole, year.share, what=f"{name} hours")
            lines.append(_line(name, year.year, part, rates.regular))
            over = _part(part, inputs.overtime, what=f"{name} overtime hours")
            lines.append(_line(f"{name} overtime premium", year.year, over, rates.ot_premium))
    man_hours = total(hours.values())
    shift = _part(man_hours.as_tracked(), inputs.second_shift, what="Second-shift hours")
    shop = _part(estimated, inputs.shop, what="Shop hours")
    lines.append(_line("Second-shift pay", None, shift, inputs.second_shift_rate))
    lines.append(_line("Shop work", None, shop, inputs.shop_rate))
    return Labor(tuple(lines), man_hours, total(line.amount for line in lines))


def _line(name: str, year: int | None, hours: Tracked, rate: Tracked) -> LaborLine:
    """Hours Not applicable: no such line. A rate Not applicable on real hours: Unknown (5.1)."""
    if hours.marker is Marker.NOT_APPLICABLE:
        amount = Tracked.not_applicable(hours.reason or f"{name}: not applicable")
    else:
        amount = product(hours, rate, what=name).to_cents()
    return LaborLine(name, year, hours, rate, amount)


def price(cost: Tracked, inputs: PriceInputs) -> Price:
    """Rules 5 to 7 for one scope, from its labor cost."""
    i = inputs

    def on(base: Tracked, rate: Tracked, what: str) -> Tracked:
        return _part(base, rate, what=what).to_cents()

    material, subs, equipment = (
        v.to_cents() for v in (i.material, i.subcontractors, i.equipment)
    )  # fmt: skip
    tools = on(cost, i.small_tools, "Small tools")
    tax = on(total([material, tools]).as_tracked(), i.sales_tax, "Sales tax")
    own = total([material, tools, tax, cost])
    overhead = on(own.as_tracked(), i.overhead, "Overhead")
    profit = on(total([own.as_tracked(), overhead]).as_tracked(), i.profit, "Profit")
    lines = (
        PriceLine("material", None, material),
        PriceLine("small_tools", i.small_tools, tools),
        PriceLine("sales_tax", i.sales_tax, tax),
        PriceLine("labor", None, cost),
        PriceLine("overhead", i.overhead, overhead),
        PriceLine("profit", i.profit, profit),
        PriceLine("subcontractors", None, subs),
        PriceLine("sub_markup", i.sub_markup, on(subs, i.sub_markup, "Subcontractor markup")),
        PriceLine("equipment", None, equipment),
        PriceLine("equipment_markup", i.equipment_markup,
                  on(equipment, i.equipment_markup, "Equipment markup")),
    )  # fmt: skip
    return Price(lines, own, total(line.amount for line in lines))


def with_bond(subtotal: Tracked, conditions: Tracked, bond: Tracked) -> tuple[Tracked, Total]:
    """Rule 8 for one scope: the bond, and the price with its share of general conditions."""
    conditions = conditions.to_cents()
    base = total([subtotal, conditions]).as_tracked()
    amount = _part(base, bond, what="Bond").to_cents()
    return amount, total([subtotal, conditions, amount])
