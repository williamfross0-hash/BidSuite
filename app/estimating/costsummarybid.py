"""A bid's Cost Summary for one scope: start it, read it, save it (design 7.15.2, 7.15.3; CS2b).

A Draft is what the page holds, saved or only typed, so the price a person sees while typing
and the price after saving come from the same sums (costsummary). Hours and the other costs are
read from the estimate lines and never typed here (7.15.2 rule 1).

TODO(design): 7.15.2 does not say what 0 means for a crew ratio or a share. Here 0 is "none on
this scope", so its added rate may stay blank.
TODO(design): 7.15 does not name the bid's "Estimator": as in the permission matrix (11.6) it is
any User on the bid team, which includes the Pricing Approver.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, transaction

from app.core import yearrates
from app.core.audit import audit_context
from app.core.models import User, WorkScope
from app.estimating import costsummary as cs
from app.estimating import estimate, steps
from app.estimating.models import Bid, CostSummary, CostSummaryRate, CostSummaryYear
from app.rules.contracts import Marker
from app.rules.tracked import Total, Tracked, total

NO_CLASS = "No wage classification"
ON_BID = "Entered on the Cost Summary"
HUNDRED = Tracked(Decimal(100), Marker.NONE)
NUMBER = re.compile(r"[0-9]{1,12}(\.[0-9]{1,4})?\Z")
PER, PERCENT, MONEY = "per", "percent", "money"
FIELDS: dict[str, tuple[str, str]] = {
    "foreman_per": ("One foreman for every … workers", PER),
    "apprentice_per": ("One apprentice for every … workers", PER),
    "overtime_pct": ("Overtime, % of hours", PERCENT),
    "second_shift_pct": ("Second shift, % of all hours", PERCENT),
    "second_shift_rate": ("Second-shift extra pay ($/hr)", MONEY),
    "shop_pct": ("Shop work, % of estimated hours", PERCENT),
    "shop_rate": ("Shop work extra cost ($/hr)", MONEY),
    "small_tools_pct": ("Small tools, % of labor", PERCENT),
    "sales_tax_pct": ("Sales tax, % of material and small tools", PERCENT),
    "overhead_pct": ("Overhead, % of cost", PERCENT),
    "profit_pct": ("Profit, % of cost plus overhead", PERCENT),
    "sub_markup_pct": ("Subcontractor markup, %", PERCENT),
    "equipment_markup_pct": ("Equipment markup, %", PERCENT),
    "general_conditions": ("General conditions ($)", MONEY),
    "bond_pct": ("Bond, % of subtotal and general conditions", PERCENT),
}
LABOR_FIELDS, PRICE_FIELDS = tuple(FIELDS)[:7], tuple(FIELDS)[7:-2]
PROJECT_FIELDS = tuple(FIELDS)[-2:]
SHARES = ("overtime_pct", "second_shift_pct", "shop_pct")  # parts of the hours: at most 100 %


class CostSummaryRefused(Exception):
    def __init__(self, reason: str, status: int = 400) -> None:
        super().__init__(reason)
        self.reason, self.status = reason, status


@dataclass(frozen=True)
class DraftYear:
    year: int
    share: Tracked
    rates: dict[str, cs.ClassRates]


@dataclass(frozen=True)
class Draft:
    foreman_class: str
    apprentice_class: str
    values: dict[str, Tracked]
    years: list[DraftYear] = field(default_factory=list)


@dataclass(frozen=True)
class Costs:
    """What the estimate lines give the page."""

    hours: dict[str, Tracked]
    material: Total
    subcontractors: Total
    equipment: Total


@dataclass(frozen=True)
class Result:
    labor: cs.Labor
    price: cs.Price
    conditions: Tracked
    bond: Tracked
    final: Total  # subtotal, general conditions and bond; counts every missing amount
    added: Total  # overhead, profit and the two markups
    added_share: Tracked  # of the price


def value(row: Any, name: str) -> Tracked:
    found: Tracked = getattr(row, name)
    return found


def costs(bid: Bid) -> Costs:
    lines = estimate.lines(bid)
    by_class: dict[str, list[Tracked]] = {}
    for line in lines:
        hours = value(line, "labor_hours")
        if hours.marker is not Marker.NOT_APPLICABLE:  # no labor on this line
            by_class.setdefault(line.wage_class.strip() or NO_CLASS, []).append(hours)
    return Costs(
        {name: total(found).as_tracked() for name, found in sorted(by_class.items())},
        total(value(line, "mat_cost") for line in lines),
        total(value(line, "sub_cost") for line in lines),
        total(value(line, name) for line in lines for name in ("equip_cost", "odc")),
    )


def classes(draft: Draft, found: Costs) -> list[str]:
    """The classes this bid uses: the crew's, then the estimate's."""
    crew = [c for c in (draft.foreman_class, draft.apprentice_class) if c]
    return list(dict.fromkeys([*crew, *found.hours]))


def read(summary: CostSummary) -> Draft:
    years = [
        DraftYear(y.year, value(y, "share_pct"), {
            r.labor_class: cs.ClassRates(value(r, "regular"), value(r, "ot_premium"))
            for r in y.rates.order_by("pk")
        })
        for y in summary.years.prefetch_related("rates")
    ]  # fmt: skip
    return Draft(summary.foreman_class, summary.apprentice_class,
                 {name: value(summary, name) for name in FIELDS}, years)  # fmt: skip


# --- what a person typed ---------------------------------------------------------------


def _number(text: str, what: str, old: Tracked | None) -> Tracked:
    """Blank is Unknown; 0 is a Known zero (5.1). A value left as it was keeps its source."""
    text = text.strip().replace(",", "").removeprefix("$").removesuffix("%").strip()
    if not text:
        return old if old is not None and old.value is None else Tracked.unknown("left blank")
    if not NUMBER.match(text):
        raise CostSummaryRefused(f"{what}: enter a number, for example 12.5, or leave it blank")
    typed = Decimal(text)
    if old is not None and old.value == typed:
        return old
    if typed == 0:
        return replace(Tracked.known_zero(f"{ON_BID} as 0"), source_ref=ON_BID)
    return Tracked(typed, Marker.NONE, source_ref=ON_BID)


def typed(saved: Draft, found: Costs, form: Mapping[str, str]) -> Draft:
    """The page's form over the saved draft."""
    values = {
        name: _number(form.get(name, ""), label, saved.values[name])
        for name, (label, _kind) in FIELDS.items()
    }
    for name in SHARES:
        share = values[name].value
        if share is not None and share > 100:
            raise CostSummaryRefused(f"{FIELDS[name][0]}: at most 100")
    draft = Draft(form.get("foreman_class", "").strip(), form.get("apprentice_class", "").strip(),
                  values)  # fmt: skip
    if draft.foreman_class and draft.foreman_class == draft.apprentice_class:
        raise CostSummaryRefused("the foreman and the apprentice need different labor classes")
    posted = {form[key]: key.removeprefix("class_") for key in form if key.startswith("class_")}
    for old in saved.years:
        rates = dict(old.rates)
        for name in classes(draft, found):
            n = posted.get(name)
            if n is None:
                continue  # a class just picked: its own saved rates, if any
            had = old.rates.get(name)
            what = f"{old.year} {name}"
            rates[name] = cs.ClassRates(
                _number(form.get(f"regular_{old.year}_{n}", ""), f"{what}, regular rate",
                        had.regular if had else None),
                _number(form.get(f"premium_{old.year}_{n}", ""), f"{what}, overtime premium",
                        had.ot_premium if had else None),
            )  # fmt: skip
        part = _number(form.get(f"share_{old.year}", ""), f"Hours in {old.year}", old.share)
        draft.years.append(DraftYear(old.year, part, rates))
    return draft


# --- the sums --------------------------------------------------------------------------


def _none_if_zero(given: Tracked) -> Tracked:
    return Tracked.not_applicable("none on this scope") if given.value == 0 else given


def _fraction(percent: Tracked) -> Tracked:
    return percent if percent.marker is Marker.NOT_APPLICABLE else percent / HUNDRED


def result(draft: Draft, found: Costs) -> Result:
    """Refused (SharesRefused) when the shares of the years do not add up to 100 %."""
    v = draft.values
    part = {name: _fraction(_none_if_zero(v[name])) for name in SHARES}
    percent = {name: _fraction(v[name]) for name in PRICE_FIELDS}
    crews = tuple(
        cs.Crew(name or f"{who} (no class chosen)", _none_if_zero(v[per]))
        for who, name, per in (
            ("Foreman", draft.foreman_class, "foreman_per"),
            ("Apprentice", draft.apprentice_class, "apprentice_per"),
        )
    )
    labor = cs.labor(
        cs.LaborInputs(
            found.hours, crews,
            tuple(cs.Year(y.year, _fraction(_none_if_zero(y.share)), y.rates) for y in draft.years),
            part["overtime_pct"], part["second_shift_pct"], v["second_shift_rate"],
            part["shop_pct"], v["shop_rate"],
        )
    )  # fmt: skip
    price = cs.price(
        labor.cost.as_tracked(),
        cs.PriceInputs(
            found.material.as_tracked(), percent["small_tools_pct"], percent["sales_tax_pct"],
            percent["overhead_pct"], percent["profit_pct"], found.subcontractors.as_tracked(),
            percent["sub_markup_pct"], found.equipment.as_tracked(),
            percent["equipment_markup_pct"],
        ),
    )  # fmt: skip
    added = total(price.amount(k) for k in ("overhead", "profit", "sub_markup", "equipment_markup"))
    conditions = v["general_conditions"].to_cents()
    bond, _ = cs.with_bond(price.subtotal.as_tracked(), conditions, _fraction(v["bond_pct"]))
    final = total([*(line.amount for line in price.lines), conditions, bond])
    whole = final.as_tracked()
    share = (
        Tracked.unknown("there is no price yet")
        if Marker.NOT_APPLICABLE in (whole.marker, added.as_tracked().marker)
        else added.as_tracked() / whole
    )
    return Result(labor, price, conditions, bond, final, added, share)


# --- saving ----------------------------------------------------------------------------


def may_change(bid: Bid, user: User) -> bool:
    return steps._may_act(bid, str(user.pk), steps.ESTIMATOR)


def check_may(bid: Bid, user: User) -> None:
    if not may_change(bid, user):
        raise CostSummaryRefused("only the bid team changes the Cost Summary", 403)


def _valid_year(raw: str) -> int:
    raw = raw.strip()
    if not (raw.isascii() and raw.isdecimal() and 2000 <= int(raw) <= 2100):
        raise CostSummaryRefused("enter the year as four digits, for example 2027")
    return int(raw)


def _add_year(summary: CostSummary, year: int, share: Tracked, user: User) -> CostSummaryYear:
    """A year with the company's rates copied in; with none, its rates are Unknown (7.15.1)."""
    made = CostSummaryYear(summary=summary, year=year, created_by=user)
    setattr(made, "share_pct", share)  # noqa: B010 (TrackedField property)
    made.save()
    company = yearrates.rates_for(summary.bid.business_unit_id, year)
    for line in company.lines.order_by("line_id") if company else ():
        row = CostSummaryRate(in_year=made, labor_class=line.labor_class, created_by=user)
        for name, given in zip(yearrates.NAMES, yearrates.values(line), strict=True):
            setattr(row, name, replace(given, source_ref=str(company)))
        row.save()
    return made


def start(bid: Bid, user: User, year: str, scope_id: str) -> CostSummary:
    """Every setting starts Unknown; the first year has all the hours."""
    check_may(bid, user)
    first = _valid_year(year)
    scope = None
    if scope_id.strip():
        known = WorkScope.objects.filter(active=True)
        scope = known.filter(pk=int(scope_id)).first() if scope_id.isdecimal() else None
        if scope is None:
            raise CostSummaryRefused("choose a scope from the list")
    try:
        with transaction.atomic(), audit_context(person=str(user.pk), source="user"):
            summary = CostSummary(bid=bid, scope=scope, created_by=user)
            for name in FIELDS:
                setattr(summary, name, Tracked.unknown("not entered"))
            summary.save()
            _add_year(summary, first, HUNDRED, user)
    except IntegrityError as e:
        raise CostSummaryRefused("this bid's Cost Summary was started already", 409) from e
    return summary


def locked(bid: Bid, shown: str | None) -> CostSummary:
    """shown = the revision the person started from; None = it was checked another way."""
    summary = CostSummary.objects.select_for_update().filter(bid=bid).first()
    if summary is None:
        raise CostSummaryRefused("start the Cost Summary first")
    if shown is not None and str(summary.revision) != shown:
        raise CostSummaryRefused(
            "someone saved this page after you opened it. Yours is not saved: open the page "
            "again to see theirs, then enter your change", 409,
        )  # fmt: skip
    return summary


def _follow(summary: CostSummary, user: User, detail: str) -> None:
    """When the bid's price comes from here, the rest of the bid follows the change."""
    from app.estimating import costsummaryprice  # noqa: PLC0415 (it imports this module)

    if summary.in_use:
        costsummaryprice.check_open(summary.bid)
        costsummaryprice.changed(summary.bid, user, detail)


@transaction.atomic
def add_year(bid: Bid, user: User, year: str, shown: str) -> None:
    check_may(bid, user)
    wanted = _valid_year(year)
    summary = locked(bid, shown)
    if summary.years.filter(year=wanted).exists():
        raise CostSummaryRefused(f"{wanted} is on the page already")
    with audit_context(person=str(user.pk), source="user"):
        zero = replace(Tracked.known_zero("no share entered yet"), source_ref=ON_BID)
        _add_year(summary, wanted, zero, user)
        summary.revision, summary.updated_by = summary.revision + 1, user
        summary.save()
        _follow(summary, user, f"Cost Summary: {wanted} added")


@transaction.atomic
def save(bid: Bid, user: User, form: Mapping[str, str]) -> None:
    """Save what was typed, all or nothing; the change log keeps old and new (7.15.3)."""
    check_may(bid, user)
    summary = locked(bid, form.get("revision", ""))
    saved, found = read(summary), costs(bid)
    draft = typed(saved, found, form)
    try:
        result(draft, found)
    except cs.SharesRefused as e:
        raise CostSummaryRefused(str(e)) from e
    with audit_context(person=str(user.pk), source="user"):
        summary.foreman_class = draft.foreman_class
        summary.apprentice_class = draft.apprentice_class
        for name, given in draft.values.items():
            setattr(summary, name, given)
        summary.revision, summary.updated_by = summary.revision + 1, user
        summary.save()
        rows = {y.year: y for y in summary.years.all()}
        for old, new in zip(saved.years, draft.years, strict=True):
            row = rows[new.year]
            if new.share != old.share:
                setattr(row, "share_pct", new.share)  # noqa: B010 (TrackedField property)
                row.updated_by = user
                row.save()
            for name, rates in new.rates.items():
                if old.rates.get(name) == rates:
                    continue
                line = row.rates.filter(labor_class=name).first() or CostSummaryRate(
                    in_year=row, labor_class=name, created_by=user
                )
                setattr(line, "regular", rates.regular)  # noqa: B010 (TrackedField property)
                setattr(line, "ot_premium", rates.ot_premium)  # noqa: B010
                line.updated_by = user
                line.save()
        _follow(summary, user, "Cost Summary changed")
