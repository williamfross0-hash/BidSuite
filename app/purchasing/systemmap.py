"""Purchasing-system criteria map (block B77; design 9.11, 4A Contracts Lead, 7.9b; AT-P28).

9.11: "The Contracts Lead enters each criterion of the system clause (DFARS 252.244-7001(c))
with its citation and baseline; the design does not restate them. Each criterion is mapped to
the BidSuite records and reports that support it, or to a company policy outside BidSuite; a
criterion with neither is listed as a gap with an owner." No criterion is seeded.

- add_criterion(by, text=, citation=, baseline=, owner=): PSC-<NNNN>; Contracts Lead only.
- add_support(by, criterion_id, kind, target, reference=): PSS-<NNNN>; a BidSuite record kind
  (a PackRecord value, the record kinds the report pack collects), a registered report key
  (management or bid report), or a company policy with where it is kept.
- set_owner(by, criterion_id, owner): who answers for the criterion while it is a gap.
- criteria_map(): one CriterionState per criterion: its supports or "Gap" with its owner.
- Management report "PS1 Purchasing-system criteria map" (no filters), with the review figure
  and the company's expected sales (9.11: Not verified / Unknown).

TODO(design): 9.11 does not say whether the map is company-wide or per bid: company-wide (the
company's purchasing system). It names no ID forms (PSC-, PSS-<NNNN>), no way to withdraw a
support (none: supports are never edited or deleted), and no gap owner when none is named
(the entering Contracts Lead). Who maps a criterion is not stated: the Contracts Lead.
TODO(design): the citation is shown "Not verified" (9.11 gives no verify step). The $50
million review figure (DFARS 244.302, as checked 2026-11-26) stays Not verified and the
company's expected sales Unknown: no 4D.3 Defaults row holds either (a company setting would
be a core change, outside this block).
TODO(design): PS1 and the pack (PS2, systempack) run through the 7.9b management-report
framework, so only Bid Managers run them; 9.11 names no audience. No pages: entry is by these
functions until a page block (a URL include is a config change).
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.db import transaction

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.estimating.grids import tracked_text
from app.estimating.models import Stamped
from app.estimating.reportdata import _person
from app.estimating.reports import BID_REPORTS, REPORTS, Report, ReportTable, register
from app.purchasing.models import CriterionSupport, PackRecord, SupportKind, SystemCriterion
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

SOURCE = "Purchasing-system criteria map"
GAP = "Gap"
CITATION_NOTE = "Not verified"
REVIEW_FIGURE = Tracked(
    Decimal(50_000_000),
    Marker.NOT_VERIFIED,
    source_ref="DFARS 244.302, as checked 2026-11-26 (design 9.11)",
)
EXPECTED_SALES = Tracked.unknown("the company's expected Government sales are not recorded")
HEADERS = ("Criterion", "Text", "Citation", "Baseline", "Supported by", "Gap owner")


class SystemMapRefused(Exception):
    """The criterion or support cannot be recorded; the message says why."""


@dataclass(frozen=True)
class CriterionState:
    criterion: SystemCriterion
    supports: tuple[str, ...]  # "<kind>: <target>" (a policy adds its reference)

    @property
    def gap(self) -> bool:
        return not self.supports


def _lead(by: User) -> None:
    if not DbRoleTable().holds(str(by.pk), Designation.CONTRACTS_LEAD):
        raise SystemMapRefused("only a Contracts Lead enters the purchasing-system criteria")


def _next(model: type[Stamped], field: str, prefix: str) -> str:
    pattern = re.compile(rf"{prefix}(\d+)\Z")
    ids = model.objects.values_list(field, flat=True)  # type: ignore[attr-defined]
    numbers = [int(m.group(1)) for i in ids if (m := pattern.match(i))]
    return f"{prefix}{max(numbers, default=0) + 1:04d}"


def _criterion(criterion_id: str) -> SystemCriterion:
    found = SystemCriterion.objects.filter(criterion_id=criterion_id).first()
    if found is None:
        raise SystemMapRefused(f"{criterion_id} is not a purchasing-system criterion")
    return found


def add_criterion(
    by: User, *, text: str, citation: str, baseline: str, owner: User | None = None
) -> SystemCriterion:
    """9.11: the Contracts Lead enters a criterion with its citation and baseline."""
    _lead(by)
    filled = {"text": text.strip(), "citation": citation.strip(), "baseline": baseline.strip()}
    missing = [name for name, value in filled.items() if not value]
    if missing:
        raise SystemMapRefused(f"give the criterion's {' and '.join(missing)}")
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        return SystemCriterion.objects.create(
            criterion_id=_next(SystemCriterion, "criterion_id", "PSC-"),
            owner=owner or by, created_by=by, **filled,
        )  # fmt: skip


def set_owner(by: User, criterion_id: str, owner: User) -> SystemCriterion:
    _lead(by)
    row = _criterion(criterion_id)
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        row.owner, row.updated_by = owner, by
        row.save(update_fields=["owner", "updated_by", "updated_at"])
    return row


def _check_target(kind: SupportKind, target: str, reference: str) -> None:
    if kind is SupportKind.RECORD and target not in {r.value for r in PackRecord}:
        kinds = ", ".join(r.value for r in PackRecord)
        raise SystemMapRefused(f"a BidSuite record is one of: {kinds}")
    if kind is SupportKind.REPORT and target not in REPORTS and target not in BID_REPORTS:
        raise SystemMapRefused(f"{target} is not a BidSuite report")
    if kind is SupportKind.POLICY and not reference:
        raise SystemMapRefused("say where the company policy is kept")


def add_support(
    by: User, criterion_id: str, kind: SupportKind, target: str, *, reference: str = ""
) -> CriterionSupport:
    """9.11: map a criterion to a BidSuite record kind, a report, or a company policy."""
    _lead(by)
    row = _criterion(criterion_id)
    target, reference = target.strip(), reference.strip()
    if not target:
        raise SystemMapRefused("name the record, report or policy")
    _check_target(kind, target, reference)
    if CriterionSupport.objects.filter(criterion=row, kind=kind.value, target=target).exists():
        raise SystemMapRefused(f"{criterion_id} is already mapped to {target}")
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        return CriterionSupport.objects.create(
            support_id=_next(CriterionSupport, "support_id", "PSS-"), criterion=row,
            kind=kind.value, target=target, reference=reference, created_by=by,
        )  # fmt: skip


def _text(support: CriterionSupport) -> str:
    label = support.target
    if support.kind == SupportKind.REPORT.value:
        found = REPORTS.get(label) or BID_REPORTS.get(label)
        label = f"{label} {found.name}" if found else label
    if support.reference:
        label += f" ({support.reference})"
    return f"{support.kind}: {label}"


def criteria_map() -> list[CriterionState]:
    """Every criterion entered, with what supports it; none = a gap (9.11, AT-P28)."""
    supports: dict[str, list[str]] = {}
    for s in CriterionSupport.objects.order_by("support_id"):
        supports.setdefault(s.criterion_id, []).append(_text(s))
    return [
        CriterionState(c, tuple(supports.get(c.criterion_id, ())))
        for c in SystemCriterion.objects.select_related("owner").order_by("criterion_id")
    ]


def map_report(user: User, filters: Mapping[str, str], now: datetime) -> ReportTable:
    """PS1: one row per criterion; a gap shows "Gap" and its owner."""
    states = criteria_map()
    rows = tuple(
        (
            s.criterion.criterion_id, s.criterion.text,
            f"{s.criterion.citation} ({CITATION_NOTE})", s.criterion.baseline,
            "; ".join(s.supports) or GAP, _person(s.criterion.owner) if s.gap else "",
        )
        for s in states
    )  # fmt: skip
    return ReportTable(
        key="PS1",
        title="Purchasing-system criteria map",
        filters_text="All criteria entered",
        headers=HEADERS,
        rows=rows,
        totals=(
            ("Criteria", str(len(states))),
            ("Gaps", str(sum(s.gap for s in states))),
            ("Review figure (expected Government sales)", tracked_text(REVIEW_FIGURE)),
            ("Company's expected sales, next 12 months", tracked_text(EXPECTED_SALES)),
        ),
        notes=(
            "Criteria of DFARS 252.244-7001(c) as the Contracts Lead entered them; "
            "citations are Not verified.",
        ),
    )


register(Report("PS1", "Purchasing-system criteria map", map_report, ()))
