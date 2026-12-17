"""Takeoff "easy to miss" checklist and legend dispositions (design 8.4a; block B64a).

answer() records the Estimator's answer for one package (Item ID prefix) and one EM-01 to
EM-09 category, with the evidence 8.4a.3 rule 3 requires; a blank answer is Unknown (no row).
easy_problems() is the 8.4 QA row "Easy-to-miss checklist complete for every in-scope
package": every package with at least one takeoff line needs an answer per category, none
Unknown or ReReview, and a TakenOff answer needs at least one Item ID (8.4a.4 note).
re_review() sets the answers of the packages a revised sheet touches to ReReview (8.4a.3
rule 1; called from aids.mark_revision). dispose() records a legends-table row's disposition
(8.4a.3 rule 4); legend_problems() is the 8.4 QA row "Every legend symbol / schedule entry /
note / keynote taken off or disposed of". The AI never sets an answer (8.4a.3 rule 2):
TKO-04 proposals reach answer() only when a person accepts them (B64b); dismiss() records a
dismissed TKO-04 candidate's reason and changes no answer.

TODO(design): 8.4a.3 rule 3 "Taken off items must have a performer (7.4f, G-12)": the
performer lives on the step 4 scope assignment (app.estimating); not checked here.
B92b (AT-SC5, 7.4f F-8 "Every easy-to-miss answer 'Out of scope' links to an exclusion"): an
Out of scope answer also records a disclosed exclusion EM-<package>-<code> with the answer's
reason (owner Estimator), so it appears on the bid's exclusion list.
TODO(design): 7.4f F-8 names no owner for that exclusion (Estimator used) and no rule for a later
answer that is no longer Out of scope; the exclusion stays (exclusions are never deleted).
TODO(design): a legend or symbol-key row counts as taken off when a Count measurement with
its tag exists on the bid (8.1 step 6 tags); keynotes always need a disposition. Schedule
entries are left to the 8.4 schedule cross-check (B68b ScheduleRow dispositions).
TODO(design): EasyItem links are never deleted; a later answer other than TakenOff leaves
them in place, unused. EM-10 to EM-15 (step 4 scope map, app.estimating) are seeded only.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from app.estimating.models import Rfi
from app.takeoff import intake
from app.takeoff.models import (
    DetailLine,
    EasyAnswer,
    EasyCategory,
    EasyDismissal,
    EasyItem,
    LegendDisposition,
    LegendRow,
    Measurement,
    Sheet,
)

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

TAKEOFF_PACKAGE = "TakeoffPackage"
RE_REVIEW = "ReReview"
# 8.4a.3 rule 3 answers a person may give, with the label shown on pages and in messages.
ANSWERS = {
    "TakenOff": "Taken off",
    "NotShown": "Not shown in documents",
    "OutOfScope": "Out of scope",
    "RFIRaised": "RFI raised",
    "NotApplicable": "Not applicable",
}
SYMBOL_KINDS = ("Legend", "Symbol key")


class ChecklistRefused(Exception):
    """An answer or disposition was not recorded; the message says why."""


def categories() -> list[EasyCategory]:
    """EM-01 to EM-09 and any added Takeoff categories, in code order (8.4a.2)."""
    return list(EasyCategory.objects.filter(applies_at=TAKEOFF_PACKAGE).order_by("code"))


def in_scope_packages(bid: Bid) -> list[str]:
    """Packages with at least one current takeoff line (8.4a.3 rule 1); superseded lines
    (B40) do not count."""
    lines = DetailLine.objects.filter(bid=bid, superseded__isnull=True)
    return sorted(set(lines.values_list("package", flat=True)))


def _lines_of(bid: Bid, item_ids: Iterable[str]) -> list[str]:
    wanted = sorted({i.strip() for i in item_ids if i.strip()})
    found = set(
        DetailLine.objects.filter(bid=bid, item_id__in=wanted).values_list("item_id", flat=True)
    )
    if missing := [i for i in wanted if i not in found]:
        raise ChecklistRefused(f"not a takeoff line of this bid: {', '.join(missing)}")
    return wanted


def _rfi(bid: Bid, rfi_id: str) -> str:
    rfi_id = rfi_id.strip()
    if not rfi_id:
        raise ChecklistRefused("link a T8 RFI of this bid")
    if not Rfi.objects.filter(bid=bid, rfi_id=rfi_id).exists():
        raise ChecklistRefused(f"{rfi_id} is not an RFI of this bid")
    return rfi_id


@transaction.atomic
def answer(
    bid: Bid,
    package: str,
    code: str,
    value: str,
    *,
    by: User,
    item_ids: Sequence[str] = (),
    sheets_reviewed: str = "",
    reason: str = "",
    rfi_id: str = "",
    ai_proposal_id: str = "",
) -> EasyAnswer:
    """Record one answer with its required evidence (8.4a.3 rule 3)."""
    category = EasyCategory.objects.filter(code=code, applies_at=TAKEOFF_PACKAGE).first()
    if category is None:
        raise ChecklistRefused(f"{code} is not a takeoff checklist category")
    if package not in {p.prefix for p in intake.packages(bid)}:
        raise ChecklistRefused(f"{package} is not a package of this bid")
    if value not in ANSWERS:
        raise ChecklistRefused(f"the answer must be one of: {', '.join(ANSWERS.values())}")
    reason, sheets_reviewed = reason.strip(), sheets_reviewed.strip()
    linked: list[str] = []
    if value == "TakenOff":
        linked = _lines_of(bid, item_ids)
        if not linked:
            raise ChecklistRefused("Taken off: link at least one Item ID")
    if value == "NotShown" and not sheets_reviewed:
        raise ChecklistRefused("Not shown in documents: list the sheets reviewed")
    if value in ("OutOfScope", "NotApplicable") and not reason:
        raise ChecklistRefused(f"{ANSWERS[value]}: give a reason")
    rfi = _rfi(bid, rfi_id) if value == "RFIRaised" else None
    row = EasyAnswer.objects.filter(bid=bid, package=package, category=category).first()
    if row is None:
        row = EasyAnswer(bid=bid, package=package, category=category, created_by=by)
    row.answer, row.reason, row.sheets_reviewed, row.rfi_id = value, reason, sheets_reviewed, rfi
    row.checked_by, row.checked_at, row.updated_by = by, timezone.now(), by
    row.ai_proposal_id = ai_proposal_id
    row.save()
    if value == "OutOfScope":
        _exclusion(bid, package, category, reason, by)
    held = set(row.items.values_list("item_id", flat=True))
    for item_id in linked:
        if item_id not in held:
            EasyItem.objects.create(answer=row, bid=bid, item_id=item_id, created_by=by)
    return row


def _exclusion(bid: Bid, package: str, category: EasyCategory, reason: str, by: User) -> None:
    """The disclosed exclusion an Out of scope answer links to (7.4f F-8; AT-SC5)."""
    from app.estimating import scope  # noqa: PLC0415 (keeps takeoff import-light)
    from app.estimating.grids import GridInputError  # noqa: PLC0415

    try:
        scope.add_exclusion(
            bid, f"EM-{package}-{category.code}", f"{category.label} ({package})", reason,
            "Estimator", by=by,
        )  # fmt: skip
    except GridInputError as exc:
        raise ChecklistRefused(str(exc)) from exc


def dismiss(
    bid: Bid, package: str, code: str, *, by: User, description: str, reason: str,
    ai_proposal_id: str,
) -> EasyDismissal:  # fmt: skip
    """A TKO-04 candidate dismissed with a reason (8.4a.3 rule 5); no answer changes."""
    if not EasyCategory.objects.filter(code=code, applies_at=TAKEOFF_PACKAGE).exists():
        raise ChecklistRefused(f"{code} is not a takeoff checklist category")
    if package not in {p.prefix for p in intake.packages(bid)}:
        raise ChecklistRefused(f"{package} is not a package of this bid")
    if not reason.strip():
        raise ChecklistRefused("Dismiss: give a reason")
    return EasyDismissal.objects.create(
        bid=bid, package=package, category_id=code, description=description.strip(),
        reason=reason.strip(), ai_proposal_id=ai_proposal_id, created_by=by,
    )  # fmt: skip


@transaction.atomic
def re_review(sheet: Sheet, *, by: User) -> list[EasyAnswer]:
    """A revised sheet resets the affected packages' answers to ReReview (8.4a.3 rule 1).
    Affected = packages of the lines and measurements on the replaced sheet."""
    touched = set(DetailLine.objects.filter(sheet=sheet).values_list("package", flat=True))
    touched |= set(Measurement.objects.filter(sheet=sheet).values_list("package", flat=True))
    reset = []
    rows = EasyAnswer.objects.filter(bid_id=sheet.bid_id, package__in=sorted(touched))
    for row in rows.exclude(answer=RE_REVIEW).order_by("package", "category_id"):
        row.answer, row.updated_by = RE_REVIEW, by
        row.save()
        reset.append(row)
    return reset


def easy_problems(bid: Bid) -> tuple[str, ...]:
    """The 8.4 Easy-to-miss QA row's failures (AT-T6); empty = Pass."""
    held = {
        (a.package, a.category_id): a
        for a in EasyAnswer.objects.filter(bid=bid).prefetch_related("items")
    }
    found = []
    for package in in_scope_packages(bid):
        for category in categories():
            row = held.get((package, category.code))
            where = f"{package}, {category.label}"
            if row is None:
                found.append(f"Easy-to-miss checklist incomplete: {where}")
            elif row.answer == RE_REVIEW:
                found.append(f"Easy-to-miss checklist incomplete: {where} (Re-review)")
            elif row.answer == "TakenOff" and not row.items.all():
                found.append(f"Easy-to-miss checklist incomplete: {where} (no Item ID)")
    return tuple(found)


@transaction.atomic
def dispose(
    row: LegendRow,
    disposition: str,
    *,
    by: User,
    item_ids: Sequence[str] = (),
    reason: str = "",
    assumption: str = "",
    rfi_id: str = "",
) -> LegendDisposition:
    """Record a legends-table row's disposition (8.4a.3 rule 4). ScopeChange links an RFI
    (rfi_id) or writes the given text to the takeoff Assumptions sheet (AT-T7)."""
    bid, reason = row.bid, reason.strip()
    found = LegendDisposition.objects.filter(row=row).first() or LegendDisposition(
        row=row, created_by=by
    )
    found.item_ids, found.assumption, found.rfi_id, found.reason = [], None, "", reason
    if disposition == "TakenOff":
        found.item_ids = _lines_of(bid, item_ids)
        if not found.item_ids:
            raise ChecklistRefused("Taken off: link at least one Item ID")
    elif disposition == "ScopeChange":
        if rfi_id.strip():
            found.rfi_id = _rfi(bid, rfi_id)
        elif assumption.strip():
            found.assumption = intake.add_assumption(
                bid,
                topic=f"{row.kind} {row.tag} on {row.sheet}",
                text=assumption.strip(),
                source=f"Legend row: {row.source}",
                by=by,
            )
        else:
            raise ChecklistRefused("Scope change: link an RFI or write the assumption")
    elif disposition in ("NoQuantity", "OutOfScope"):
        if not reason:
            raise ChecklistRefused("give a reason")
    else:
        raise ChecklistRefused("disposition: TakenOff, ScopeChange, NoQuantity or OutOfScope")
    found.disposition, found.updated_by = disposition, by
    found.save()
    return found


def legend_problems(bid: Bid) -> tuple[str, ...]:
    """The 8.4 legend QA row's failures (AT-T7): rows on register sheets without a
    disposition; a legend or symbol-key row whose tag has a Count measurement counts as
    taken off."""
    counts = Measurement.objects.filter(bid=bid, tool="Count").exclude(tag="")
    counted = set(counts.values_list("tag", flat=True))
    rows = LegendRow.objects.filter(
        bid=bid, sheet__replaced_by__isnull=True, disposition__isnull=True
    ).select_related("sheet")
    return tuple(
        f"{r.kind} {r.tag} on {r.sheet}: no disposition"
        for r in rows.order_by("sheet_id", "pk")
        if not (r.kind in SYMBOL_KINDS and r.tag in counted)
    )
