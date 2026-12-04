"""5.6 Ethics guards on bid pricing (block B60b; Estimating §4 ethics rules).

- No feature shares one supplier's price with another: T7 rows stay inside the bid team
  (B22 grids), and foreign_supplier_content() finds another supplier's name, quote number
  or price in text meant for one supplier, for every supplier-facing writer to refuse
  (CLAUDE.md 5: "A supplier message never carries another supplier's price, quote number
  or name").
- Competitor names in quote-leveling notes are flagged: QA check 5.6-CN (holds=False)
  lists every T7 note and level-adjustment basis that names one of the bid's competitors.
- Items tagged "possible conflict / improperly received" go to the Ethics Reviewer:
  tag_conflict() records a quote_conflict row and takes the quote out of pricing (no
  longer selected; quotes.prepare refuses selecting it; priced_in() skips it) until
  clear_conflict() by the Ethics Reviewer, with a reason. ethics_queue() is the Ethics
  Reviewer's list. Tags are kept (a later tag is a new row).

Build choices (B60b plan, standing approval 2026-12-03), each TODO(design):
- 5.6 names no source for competitor names: the bid team lists them (BidCompetitor);
  matching is case-insensitive and whole-word. "Leveling notes" = the T7 text columns
  below plus level_adjustment.basis.
- 5.6 "items tagged": T7 quote rows (where supplier pricing enters); "used in pricing" =
  selected on T7. Any bid-team member may tag; tagging clears the selection. The Ethics
  Reviewer is the company designation (B15c3a, one person); 5.6 gives no decision other
  than clearing, so a quote not cleared simply stays out of pricing.
"""

from __future__ import annotations

import re

from django.db import transaction
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.estimating import evaluation
from app.estimating.acceptance import TestResult
from app.estimating.bidrecords import RecordRefused, _on_team
from app.estimating.models import Bid, BidCompetitor, LevelAdjustment, QuoteConflict, QuoteLevel

CHECK_COMPETITOR = "5.6-CN"
NOTE_COLUMNS = (
    "selection_reason",
    "gap_note",
    "scope_in",
    "scope_out",
    "alternates",
    "flowdown_exceptions",
    "lead_time",
)


def is_ethics_reviewer(user: User) -> bool:
    return DbRoleTable().holds(str(user.pk), Designation.ETHICS_REVIEWER)


def open_tag(row: QuoteLevel) -> QuoteConflict | None:
    """The quote's tag waiting for the Ethics Reviewer, if any (5.6)."""
    waiting = QuoteConflict.objects.filter(bid_id=row.bid_id, level_id=row.level_id)
    return waiting.filter(cleared_by__isnull=True).first()


# ---- competitor names in leveling notes ----
def add_competitor(bid: Bid, name: str, *, by: User) -> BidCompetitor:
    if not _on_team(bid, by):
        raise RecordRefused("only the bid team may list competitors")
    name = name.strip()
    if not name:
        raise RecordRefused("a competitor needs a name")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        found = BidCompetitor.objects.filter(bid=bid, name=name).first()
        return found or BidCompetitor.objects.create(bid=bid, name=name, created_by=by)


def _named(text: str, names: list[str]) -> list[str]:
    return [n for n in names if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.IGNORECASE)]


def competitor_flags(bid: Bid) -> TestResult:
    """QA 5.6-CN: every leveling note that names a competitor of the bid."""
    names = list(BidCompetitor.objects.filter(bid=bid).values_list("name", flat=True))
    if not names:
        return TestResult.passed()
    found: list[str] = []
    for row in QuoteLevel.objects.filter(bid=bid).order_by("level_id"):
        for column in NOTE_COLUMNS:
            for name in _named(getattr(row, column), names):
                found.append(f"T7 {row.level_id} {column}: names competitor {name!r}")
    for adj in LevelAdjustment.objects.filter(bid=bid).order_by("level_id", "adj_id"):
        for name in _named(adj.basis, names):
            found.append(f"T7 {adj.level_id} adjustment {adj.adj_id}: names competitor {name!r}")
    return TestResult.failed(found) if found else TestResult.passed()


# ---- possible conflict / improperly received ----
def tag_conflict(row: QuoteLevel, reason: str, *, by: User) -> QuoteConflict:
    """Route a quote to the Ethics Reviewer; it leaves pricing until cleared."""
    if not _on_team(row.bid, by):
        raise RecordRefused("only the bid team may tag a quote")
    if not reason.strip():
        raise RecordRefused("say why the quote is a possible conflict or improperly received")
    if open_tag(row) is not None:
        raise RecordRefused("the quote is already waiting for the Ethics Reviewer")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=reason):
        tag = QuoteConflict.objects.create(
            bid_id=row.bid_id, level_id=row.level_id, reason=reason.strip(), created_by=by
        )
        if row.selected is not None:
            row.selected, row.updated_by = None, by
            row.save()
    return tag


def clear_conflict(row: QuoteLevel, reason: str, *, by: User) -> QuoteConflict:
    """The Ethics Reviewer clears a tagged quote, with a reason (5.6)."""
    if not is_ethics_reviewer(by):
        raise RecordRefused("only the Ethics Reviewer may clear a tagged quote")
    tag = open_tag(row)
    if tag is None:
        raise RecordRefused("the quote is not waiting for the Ethics Reviewer")
    if not reason.strip():
        raise RecordRefused("the Ethics Reviewer's decision needs a reason")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=reason):
        tag.cleared_by, tag.cleared_at, tag.clear_reason = by, timezone.now(), reason.strip()
        tag.updated_by = by
        tag.save()
    return tag


def ethics_queue(user: User) -> list[QuoteConflict]:
    """The tags waiting for a decision; only the Ethics Reviewer sees them."""
    if not is_ethics_reviewer(user):
        return []
    waiting = QuoteConflict.objects.filter(cleared_by__isnull=True)
    return list(waiting.order_by("created_at"))


# ---- no sharing one supplier's price with another ----
def foreign_supplier_content(text: str, bid: Bid, vendor: str) -> list[str]:
    """What text meant for vendor gives away about other suppliers' T7 quotes: their
    names, quote numbers or quoted amounts. Empty = nothing found."""
    found: list[str] = []
    others = QuoteLevel.objects.filter(bid=bid).exclude(bidder__iexact=vendor.strip())
    for row in others.order_by("level_id"):
        if row.bidder.strip() and _named(text, [row.bidder.strip()]):
            found.append(f"another supplier's name ({row.level_id})")
        if row.quote_ref.strip() and row.quote_ref.strip() in text:
            found.append(f"another supplier's quote number ({row.level_id})")
        value = getattr(row, "original_amount").value  # noqa: B009
        if value is not None and value != 0:
            plain = f"{value.normalize():f}"
            shown = {plain, f"{value:,.2f}", f"{value:.2f}"}
            if any(re.search(rf"(?<![\d.,]){re.escape(s)}(?![\d])", text) for s in shown):
                found.append(f"another supplier's price ({row.level_id})")
    return found


def load() -> None:
    """Called by apps.py: the 5.6 competitor-name QA check."""
    evaluation.register(
        evaluation.Kind.QA, CHECK_COMPETITOR, competitor_flags,
        name="Competitor names in quote-leveling notes (5.6)", holds=False,
    )  # fmt: skip
