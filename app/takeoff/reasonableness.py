"""Reasonableness checks (design 8.4; Takeoff § "Reasonableness checks"; B109e).

8.4: "Floor finish area vs floor plan area; wall area vs length x height; concrete volume vs
footprint x thickness; variance over 5% requires an explanation. Warning when no check is
recorded". The estimator records a check: its kind, the Item IDs it covers and the reference
worked out from the drawings, with its basis. The compared value is the total() of those
current lines' raw quantities; a listed line that is missing, superseded or Unknown makes it
Unknown (Unknown never becomes zero). Variance = |value - reference| / reference x 100, worked
out with Tracked arithmetic, so a zero reference gives Unknown.

A check fails when its variance is over 5% or Unknown and it has no explanation. Records are
never deleted; an explanation can be added later. The 5% limit is the 8.4 build rule.
TODO(design): 8.4 does not say who may record a check or whether the reference needs a unit;
any bid team member records one, and the basis text carries the unit.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total
from app.takeoff.detail import current_lines
from app.takeoff.models import REASONABLENESS_KINDS, ReasonablenessCheck

SOURCE = "Takeoff QA page"
LIMIT = Decimal("5")  # percent, 8.4 build rule


class ReasonablenessRefused(Exception):
    """A check is refused (wrong kind, no lines, unknown Item ID, no reference or basis)."""


@dataclass(frozen=True)
class Evaluated:
    check: ReasonablenessCheck
    value: Tracked
    variance: Tracked
    problems: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.problems


def _reference(text: str) -> Tracked:
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        value = Decimal("NaN")
    if not value.is_finite() or value <= 0:
        raise ReasonablenessRefused("reference: enter a number above 0")
    return Tracked(value, Marker.NONE, source_ref="estimator, from the drawings")


def record(
    bid: Bid, kind: str, item_ids: list[str], reference: str, *, basis: str, explanation: str,
    by: User,
) -> ReasonablenessCheck:  # fmt: skip
    if kind not in REASONABLENESS_KINDS:
        raise ReasonablenessRefused("choose what is compared")
    ids = list(dict.fromkeys(i.strip() for i in item_ids if i.strip()))
    if not ids:
        raise ReasonablenessRefused("list the Item IDs the check covers")
    known = set(current_lines(bid).filter(item_id__in=ids).values_list("item_id", flat=True))
    missing = [i for i in ids if i not in known]
    if missing:
        raise ReasonablenessRefused(f"not a current takeoff line: {', '.join(missing)}")
    if not basis.strip():
        raise ReasonablenessRefused("say how the reference was worked out, with its unit")
    check = ReasonablenessCheck(
        bid=bid, kind=kind, item_ids=ids, reference_basis=basis.strip(),
        explanation=explanation.strip(), created_by=by,
    )  # fmt: skip
    setattr(check, "reference", _reference(reference))  # noqa: B010
    with audit_context(person=str(by.pk), source=SOURCE, reason=""):
        check.save()
    return check


def explain(check: ReasonablenessCheck, text: str, *, by: User) -> None:
    if not text.strip():
        raise ReasonablenessRefused("enter the explanation")
    check.explanation, check.updated_by = text.strip(), by
    with audit_context(person=str(by.pk), source=SOURCE, reason="variance explained"):
        check.save()


def evaluate(check: ReasonablenessCheck) -> Evaluated:
    current = current_lines(check.bid).filter(item_id__in=check.item_ids)
    held: dict[str, Tracked] = {ln.item_id: getattr(ln, "raw_quantity") for ln in current}  # noqa: B009
    quantities = [held.get(i, Tracked.unknown(f"{i} not current")) for i in check.item_ids]
    value = total(quantities).as_tracked()
    reference: Tracked = getattr(check, "reference")  # noqa: B009
    variance = Tracked.unknown("compared value Unknown")
    if value.value is not None:
        difference = value - reference
        if difference.value is not None and difference.value < 0:
            difference = difference.negate()
        variance = (difference / reference * Tracked(Decimal(100), Marker.NONE)).rounded()
    problems: list[str] = []
    if not check.explanation:
        if variance.value is None:
            problems.append(f"check {check.pk} ({check.kind}): variance Unknown, no explanation")
        elif variance.value > LIMIT:
            problems.append(
                f"check {check.pk} ({check.kind}): variance {variance.value}% is over 5%"
                " and has no explanation"
            )
    return Evaluated(check, value, variance, tuple(problems))


def evaluate_all(bid: Bid) -> list[Evaluated]:
    return [evaluate(c) for c in ReasonablenessCheck.objects.filter(bid=bid).order_by("pk")]
