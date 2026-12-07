"""AI task EST-15 ROM draft (design 7.8 row EST-15, 7.4g §9, 10.2a; block B56).

The task proposes ROM lines for one subcontracted, supplier or service-quoted package: per
item and cost kind, the rate source of its rate (a bid rate-card wage class or a history
reference). The response schema has no rate, cost, amount or total field, so the model
cannot supply a rate from its own knowledge or fill a line that has no source (AT-ROM1); a
missing rate goes in missing_inputs (4D.7). It runs only through tasks.start_task on an
accepted offer (B28b). When the Estimator accepts a line, write_15 adds it to the
package's Draft EST-15 ROM through app.estimating.romestimate: the program reads the
quantity (takeoff, or the T5 line's Calculated or Owner quantity with its source), the T5
production rate and the rate itself, and works out every extension and total (10.4 3).
Nothing sets an approval, a status or a price; the ROM stays Draft until a person accepts
it on the ROM tab. No quote is sent (5.5).

TODO(design): 7.8 names no offer for EST-15: 7.4g §1's pre-quote trigger is used: an item
assigned to a Subcontract, Supplier or Service quote package offers EST-15 for that package
(source package:<bid>:<version>:<package>), once per package and version. 7.4g "at least one
quantified item" is not checked at the offer (the ROM line shows Unknown until quantified).
TODO(design): 7.4g §9 names no record for an accepted line: the first accepted line builds a
Draft R1 Pre-quote ROM with the basis below; later accepted lines join that package's current
Draft EST-15 ROM (romestimate.add_line). Its Sub OH&P trade is left blank (Unknown) for the
Estimator to set on the ROM tab.
TODO(design): 7.4e historical_cost is not built: the history slot is Unknown and a History
line is refused. The production rate of a Labor line is the item's T5 production rate (7.6),
Unknown without a T5 line; 7.4g does not say where a ROM's production rate comes from.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from app.ai import esttasks, tasks
from app.ai.contracts import CATEGORY_ORDER, AiInput, AiTask
from app.ai.esttemplates import ASSET, EST_15
from app.ai.latetasks import LINE_FIELDS, _record
from app.ai.midtasks import ESTIMATOR
from app.ai.models import CURRENT_START, AiTaskStart
from app.ai.schemas.estimating import RomDraftOut
from app.estimating import romestimate
from app.estimating.grids import GridInputError
from app.estimating.models import EstimateLine, RomEstimate, ScopeAssignment, TradePackage
from app.estimating.reconcile import tracked
from app.estimating.release import latest_version
from app.estimating.scope import QUOTED
from app.estimating.typedsnapshots import bid_rates
from app.rules.tracked import Tracked

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TASK_15 = AiTask("EST-15", EST_15.template_id, ASSET, RomDraftOut, False, CATEGORY_ORDER[-1])
TEMPLATES = {EST_15.template_id: EST_15}
BASIS = "EST-15 AI draft: lines accepted one by one by the Estimator (7.4g §9)"
R1 = "R1 Quantity-based"
PACKAGE_FIELDS = (
    "package_id", "title", "scope_description", "inclusions_to_confirm",
    "exclusions_to_confirm", "drawing_refs", "work_package", "performer",
)  # fmt: skip
RATE_FIELDS = ("key", "kind", "unit", "base_rate", "fringe", "burden_pct", "source")


def _offered_package(bid: Bid) -> TradePackage | None:
    """The package of the offer this start accepted, on the latest version (else None)."""
    start_pk = CURRENT_START.get()
    if start_pk is None:
        return None
    start = AiTaskStart.objects.filter(pk=start_pk).select_related("offer").first()
    source = start.offer.source if start and start.offer else ""
    version = latest_version(bid)
    prefix = f"package:{bid.bid_id}:{version.pk if version else ''}:"
    if version is None or not source.startswith(prefix):
        return None
    return TradePackage.objects.filter(
        bid=bid, version=version, package_id=source[len(prefix) :]
    ).first()


def _items(bid: Bid, package: TradePackage) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for a in ScopeAssignment.objects.filter(
        bid=bid, version=package.version, package_id=package.package_id
    ).order_by("item_id"):
        line = EstimateLine.objects.filter(bid=bid, item_id=a.item_id).first()
        out.append(
            {
                "item_id": a.item_id,
                "performer": a.performer,
                "estimate_line": _record(line, LINE_FIELDS) if line else None,
            }
        )
    return out


def input_15(bid: Bid) -> AiInput:
    """The offered package, its items with their T5 lines, the bid rate table; history
    Unknown (7.4e not built). No quote (5.5)."""
    package = _offered_package(bid)
    slots: dict[str, object] = {
        "bid": esttasks._bid(bid),
        "package": None,  # Unknown: the gate slot stops the call
        "items": [],
        "rate_cards": [
            {**_record(r, RATE_FIELDS), "card": r.card_name, "as_of": r.as_of.isoformat()}
            for r in bid_rates(bid)
        ],
        "history": None,
    }
    if package is not None:
        slots["package"] = _record(package, PACKAGE_FIELDS)
        slots["items"] = _items(bid, package)
    return AiInput(slots=slots, categories=esttasks._categories(bid, []))


def _spec(bid: Bid, row: Mapping[str, Any]) -> romestimate.LineSpec:
    """The line as the program builds it: the rate read from its cited source, the
    production rate from T5. The model gives no figure."""
    kind, ref = row.get("rate_source_kind") or "", row.get("rate_reference") or ""
    line = EstimateLine.objects.filter(bid=bid, item_id=row["item_id"]).first()
    if kind == "History":
        raise tasks.DecisionRefused(
            "No history record can be read: the cost history store (7.4e) is not built"
        )
    if kind == "RateCard":
        if row["cost_kind"] != "Labor":
            raise tasks.DecisionRefused("A rate-card source is for Labor lines only (4D.3)")
        if ref not in {r.key for r in bid_rates(bid)}:
            raise tasks.DecisionRefused(f"No bid rate-card line {ref!r} (4D.3)")
        rate = romestimate.rate_card(bid, ref, line.wage_decision if line else "")
    else:
        rate = romestimate.no_rate()  # Unknown, never zero (AT-ROM1)
    prod = (
        tracked(line, "prod_rate")
        if line is not None
        else Tracked.unknown("no T5 production rate for this item (7.6)")
    )
    if line is None or line.quantity_source == "Takeoff":
        return romestimate.LineSpec(row["cost_kind"], rate, row["item_id"], "Takeoff",
                                    prod_rate=prod)  # fmt: skip
    # A Calculated (-EST) or Owner quantity: the T5 line's quantity with its source.
    return romestimate.LineSpec(
        row["cost_kind"], rate, row["item_id"], line.quantity_source, tracked(line, "qty"),
        line.unit, prod,
    )  # fmt: skip


def _draft(bid: Bid, package_id: str) -> RomEstimate | None:
    version = latest_version(bid)
    found = RomEstimate.objects.filter(
        bid=bid, version=version, package_id=package_id, purpose="Pre-quote", rom_class=R1,
        status="Draft", basis=BASIS,
    ).order_by("-rom_id")  # fmt: skip
    return next((r for r in found if romestimate.status(r) == "Draft"), None)


def write_15(bid: Bid, user: User, row: Mapping[str, Any]) -> None:
    """An accepted line joins the package's Draft EST-15 ROM (the first builds it)."""
    version = latest_version(bid)
    package_id, item_id = row["package_id"], row["item_id"]
    if not ScopeAssignment.objects.filter(
        bid=bid, version=version, item_id=item_id, package_id=package_id
    ).exists():
        raise tasks.DecisionRefused(f"Item {item_id} is not assigned to package {package_id}")
    spec = _spec(bid, row)
    try:
        rom = _draft(bid, package_id)
        if rom is None:
            romestimate.build_r1(bid, package_id, [spec], purpose="Pre-quote", basis=BASIS, by=user)
        else:
            romestimate.add_line(rom, spec, by=user)
    except GridInputError as error:
        raise tasks.DecisionRefused(f"The ROM refused it: {error}") from None


def offer_on_assignment(
    sender: object, instance: ScopeAssignment, created: bool, **_: object
) -> None:
    """post_save on ScopeAssignment: an item in a Subcontract, Supplier or Service quote
    package offers EST-15 for that package (7.4g §1 pre-quote). No AI call."""
    if instance.package_id and instance.performer in QUOTED:
        tasks.offer(
            instance.bid,
            TASK_15.task_id,
            f"Package to estimate (ROM): {instance.package_id}",
            f"package:{instance.bid_id}:{instance.version_id}:{instance.package_id}",
        )


SPEC = tasks.TaskSpec(TASK_15, "Draft a ROM for the package", (4, 5), (ESTIMATOR,), "lines",
                      input_15)  # fmt: skip


def load() -> None:
    """Called from apps.py: registers EST-15 and its writer."""
    tasks.register(SPEC)
    tasks.WRITERS[TASK_15.task_id] = write_15
