"""Service-quote price, T12-S release checklist, approvals and quote letter (design 7.11 step 6
and "Service quotes pass a short release checklist (T12-S)", 4D.3, 5.4; block B33c1).

- save_terms(bid, terms, by=), stored_terms(bid), quote_price(bid): the quote's PricingTerms
  are kept (QuoteTerms) and its price worked out through lines.price_quote (B33a).
- record(bid, kind, by=, ...): a T12-S record (export-control screen, customer flowdowns
  reviewed, T1 exception) or a 7.11 step 6 approval (estimator, Second Reviewer, Pricing
  Approver). Authority comes from the role table and the bid team, never typed text (5.4).
- release_checklist(bid): the frozen ReleaseChecklist; generate_quote_letter(bid, by=): the
  frozen GenerateQuoteLetter (AT-SQ1).

TODO(design): 7.11 "exceeds the company threshold (4D.3)": 4D.3 holds tiers, not one
threshold; the quote exceeds it when its price falls above tier 1 of the bid's tiers (5.4
material test, capturegates.material). Price or tiers Unknown: the second review is needed.
TODO(design): 7.11 names no preparer: the bid's starter (B17a) and the estimator who
approved. Who records the export-control screen (the bid team) and the flowdown review (the
Contracts Lead on the team) is not stated. An approval counts only at the price it was made at.
TODO(design): T1 rows marked Inapplicable already carry a rationale and need no mapping.
TODO(design): 7.11 step 6 lists the estimator and Pricing Approver approvals before the letter:
the letter needs both (current) besides every applicable T12-S check. The 4D.4 G intake
(lines.unknown_intake) is not one of the six 7.11 checks and is shown, not checked.
TODO(design): 7.11 gives the quote letter no contents: header, lines, strategy, price, PO
terms and lead times from BidSuite records, no signature field; bid status (5.3) unchanged.
"""

from datetime import date

from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.core.pdflock import html_to_pdf
from app.estimating import priceschedule
from app.estimating.capturegates import material
from app.estimating.contracts import BidType
from app.estimating.models import Bid, BidTeamMember, ComplianceReq, ComplianceReqItem
from app.estimating.outputs import _store
from app.estimating.rawdata import banner
from app.estimating.releaseterms import cmmc_missing, terms
from app.estimating.transitions import file_of
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.servicequote import deliverables, lines
from app.servicequote.contracts import PricingTerms, QuotePrice, QuoteRefused, ReleaseCheck
from app.servicequote.models import QuoteRecord, QuoteTerms, RecordKind

CHECKS: tuple[str, ...] = (  # 7.11 T12-S, in the design's order
    "Every T1 requirement mapped to a quote line or a stated exception.",
    "Quality deliverables (certificates, test reports, FAI, CDRL) priced.",
    "Export-control screen recorded.",
    "Customer flowdowns reviewed.",
    "Second review by someone other than the preparer when the quote exceeds the company "
    "threshold (4D.3).",
    "CMMC level the customer's flowdown requires and the recorded status (as T12 check 9).",
)
APPROVALS = (RecordKind.ESTIMATOR, RecordKind.SECOND_REVIEW, RecordKind.PRICE)
NEEDS_PRICE = frozenset(APPROVALS)


# ---- terms and price ----
def stored_terms(bid: Bid) -> PricingTerms:
    row = QuoteTerms.objects.filter(quote=lines.quote_of(bid)).first()
    if row is None:
        return PricingTerms()
    return PricingTerms(
        row.rounding,
        getattr(row, "material_handling"),  # noqa: B009
        getattr(row, "ceiling"),  # noqa: B009
        row.escalation_bearer,
    )


def save_terms(bid: Bid, values: PricingTerms, *, by: User) -> None:
    lines.require_team(bid, by)
    if values.rounding is not None and values.rounding <= 0:
        raise QuoteRefused("the rounding step must be above zero")
    quote = lines.quote_of(bid)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row = QuoteTerms.objects.filter(quote=quote).first()
        if row is None:
            row = QuoteTerms(quote=quote, created_by=by)
        else:
            row.updated_by = by
        row.rounding = values.rounding
        setattr(row, "material_handling", values.material_handling)  # noqa: B010
        setattr(row, "ceiling", values.ceiling)  # noqa: B010
        row.escalation_bearer = values.escalation_bearer.strip()
        row.save()


def quote_price(bid: Bid) -> QuotePrice:
    return lines.price_quote(bid, stored_terms(bid))


def _price(bid: Bid) -> Tracked:
    return quote_price(bid).price


# ---- records ----
def _latest(bid: Bid, kind: RecordKind, req_id: str = "") -> QuoteRecord | None:
    rows = QuoteRecord.objects.filter(quote=lines.quote_of(bid), kind=kind)
    if req_id:
        rows = rows.filter(req_id=req_id)
    return rows.order_by("-record_id").first()


def records(bid: Bid) -> list[QuoteRecord]:
    return list(QuoteRecord.objects.filter(quote=lines.quote_of(bid)).order_by("record_id"))


def _same_price(row: QuoteRecord | None, price: Tracked) -> bool:
    held: Tracked | None = None if row is None else getattr(row, "price")  # noqa: B009
    return held is not None and held.value is not None and held.value == price.value


def current(bid: Bid, kind: RecordKind) -> QuoteRecord | None:
    """The approval of this kind in force: made at the quote's present (known) price."""
    row = _latest(bid, kind)
    price = _price(bid)
    return row if price.value is not None and _same_price(row, price) else None


def preparers(bid: Bid) -> set[int]:
    """The bid's starter and every estimator who approved the quote (see TODO above)."""
    found = QuoteRecord.objects.filter(quote=lines.quote_of(bid), kind=RecordKind.ESTIMATOR)
    return {bid.created_by_id, *found.values_list("person_id", flat=True)}


def _holds_on_bid(bid: Bid, by: User, designation: Designation) -> bool:
    if not DbRoleTable().holds(str(by.pk), designation):
        return False
    team_only = designation in (Designation.SECOND_REVIEWER, Designation.PRICING_APPROVER)
    members = BidTeamMember.objects.filter(bid=bid, user_id=by.pk)
    return members.filter(designation=designation).exists() if team_only else members.exists()


def second_review_needed(bid: Bid) -> tuple[bool, str]:
    found = material(bid, _price(bid))
    if not found.known:
        return True, found.reason
    if found.tier_no == 1:
        return False, "the quote is within tier 1 of the threshold table"
    return True, f"the quote price falls in threshold tier {found.tier_no}"


def _authority(bid: Bid, kind: RecordKind, by: User) -> str:
    """The designation the record is made under; raises QuoteRefused when not held."""
    if kind is RecordKind.FLOWDOWNS:
        if not _holds_on_bid(bid, by, Designation.CONTRACTS_LEAD):
            raise QuoteRefused("the Contracts Lead on the bid team reviews customer flowdowns")
        return Designation.CONTRACTS_LEAD.value
    if kind is RecordKind.SECOND_REVIEW:
        if not _holds_on_bid(bid, by, Designation.SECOND_REVIEWER):
            raise QuoteRefused("the second review needs the bid's Second Reviewer")
        if by.pk in preparers(bid):
            raise QuoteRefused("the Second Reviewer cannot be the preparer")
        return Designation.SECOND_REVIEWER.value
    if kind is RecordKind.PRICE:
        if not _holds_on_bid(bid, by, Designation.PRICING_APPROVER):
            raise QuoteRefused("the price approval needs the bid's Pricing Approver")
        if current(bid, RecordKind.ESTIMATOR) is None:
            raise QuoteRefused("the price approval waits for the estimator's approval")
        tier = material(bid, _price(bid))
        if not tier.known:
            raise QuoteRefused(tier.reason)  # 5.4 / G-1: never below the threshold table
        if tier.approver not in (Designation.PRICING_APPROVER.value, ""):
            if not DbRoleTable().holds(str(by.pk), tier.approver):
                raise QuoteRefused(f"threshold tier {tier.tier_no} needs the {tier.approver}")
        return Designation.PRICING_APPROVER.value
    lines.require_team(bid, by)  # estimator, export screen, exception: the bid team (11.6)
    return ""


def record(
    bid: Bid,
    kind: RecordKind,
    *,
    by: User,
    official_name: str,
    evidence_file: str = "",
    answer: str = "",
    reason: str = "",
    req_id: str = "",
) -> QuoteRecord:
    """Make one record. Approvals need a known price and a current evidence file of the bid."""
    designation = _authority(bid, kind, by)
    price = _price(bid)
    if kind in NEEDS_PRICE and price.value is None:
        raise QuoteRefused(f"the quote price is Unknown: {price.reason or 'not priced'}")
    if kind in NEEDS_PRICE and file_of(bid, evidence_file) is None:
        raise QuoteRefused("choose a current evidence file of this bid")
    if kind is RecordKind.EXPORT_SCREEN and answer not in ("Yes", "No"):
        raise QuoteRefused("answer whether export-controlled drawings or data are present")
    if kind is RecordKind.EXCEPTION:
        if not ComplianceReq.objects.filter(bid=bid, req_id=req_id).exists():
            raise QuoteRefused(f"T1 row {req_id!r} is not on this quote")
        if not reason.strip():
            raise QuoteRefused("a stated exception needs its reason")
    if not official_name.strip():
        raise QuoteRefused("the official's name is required")
    stored = price if kind in NEEDS_PRICE else Tracked.not_applicable("not an approval")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row = QuoteRecord(
            quote=lines.quote_of(bid),
            kind=kind.value,
            req_id=req_id,
            answer=answer,
            reason=reason.strip(),
            person=by,
            official_name=official_name.strip(),
            designation=designation,
            on=date.today(),
            evidence_file=evidence_file,
            created_by=by,
        )
        setattr(row, "price", stored)  # noqa: B010
        row.save()
    return row


# ---- T12-S ----
def _mapped(bid: Bid) -> ReleaseCheck:
    svc = {line.item_id for line in lines.lines(bid)}
    links = ComplianceReqItem.objects.filter(bid=bid, item_id__in=svc)
    linked = set(links.values_list("req_id", flat=True))
    excepted = set(
        QuoteRecord.objects.filter(
            quote=lines.quote_of(bid), kind=RecordKind.EXCEPTION
        ).values_list("req_id", flat=True)
    )
    reqs = ComplianceReq.objects.filter(bid=bid).exclude(applicability="Inapplicable")
    open_ = sorted(set(reqs.values_list("req_id", flat=True)) - linked - excepted)
    detail = f"not mapped: {', '.join(open_)}" if open_ else "every T1 row mapped or excepted"
    return ReleaseCheck(CHECKS[0], not open_, detail)


def _priced(bid: Bid) -> ReleaseCheck:
    unpriced = [
        d.item_id
        for d in deliverables.deliverables(bid)
        if d.deliverables and d.documentation_cost.marker not in (Marker.NONE, Marker.KNOWN_ZERO)
    ]
    if unpriced:
        return ReleaseCheck(CHECKS[1], False, f"documentation cost Unknown: {', '.join(unpriced)}")
    return ReleaseCheck(CHECKS[1], True, "every listed deliverable priced in column X")


def _export(bid: Bid) -> ReleaseCheck:
    row = _latest(bid, RecordKind.EXPORT_SCREEN)
    if row is None:
        return ReleaseCheck(CHECKS[2], None, "not recorded")
    held = bid.categories.filter(category=InformationCategory.EXPORT_CONTROLLED.value).exists()
    if row.answer == "Yes" and not held:
        detail = "export-controlled data found, but the bid is not marked Export-controlled (5.5)"
        return ReleaseCheck(CHECKS[2], False, detail)
    return ReleaseCheck(CHECKS[2], True, f"recorded: export-controlled data {row.answer}")


def _flowdowns(bid: Bid) -> ReleaseCheck:
    row = _latest(bid, RecordKind.FLOWDOWNS)
    detail = "not recorded" if row is None else f"reviewed by {row.official_name} on {row.on}"
    return ReleaseCheck(CHECKS[3], None if row is None else True, detail)


def _second_review(bid: Bid) -> ReleaseCheck:
    needed, why = second_review_needed(bid)
    if not needed:
        return ReleaseCheck(CHECKS[4], True, why)
    row = current(bid, RecordKind.SECOND_REVIEW)
    if row is not None and row.person_id not in preparers(bid):
        return ReleaseCheck(CHECKS[4], True, f"{why}; reviewed by {row.official_name}")
    return ReleaseCheck(CHECKS[4], False, f"{why}; no second review at the present price")


def _cmmc(bid: Bid) -> ReleaseCheck:
    if bid.bid_type != BidType.DEFENSE.value:
        return ReleaseCheck(CHECKS[5], True, "the quote is not of bid type Defense", False)
    missing = cmmc_missing(bid, terms(bid))
    detail = "; ".join(missing) or "CMMC level and status recorded"
    return ReleaseCheck(CHECKS[5], not missing, detail)


def release_checklist(bid: Bid, /) -> tuple[ReleaseCheck, ...]:
    """T12-S (7.11): every check for the quote, in order (the frozen ReleaseChecklist)."""
    lines.quote_of(bid)
    return (
        _mapped(bid),
        _priced(bid),
        _export(bid),
        _flowdowns(bid),
        _second_review(bid),
        _cmmc(bid),
    )


def blockers(bid: Bid) -> list[str]:
    """Why the quote letter cannot be generated now ([] = it can)."""
    out = [f"{c.check} {c.detail}" for c in release_checklist(bid) if c.applies and not c.passed]
    for kind in (RecordKind.ESTIMATOR, RecordKind.PRICE):
        if current(bid, kind) is None:
            out.append(f"{kind.label} missing at the present price (7.11 step 6)")
    return out


# ---- the quote letter ----
def _money(t: Tracked) -> str:
    return "" if t.value is None else f"{t.to_cents().value:,.2f}"


def letter_html(bid: Bid, *, by: User) -> str:
    quote, price = lines.quote_of(bid), quote_price(bid)
    by_item = {p.item_id: p for p in price.lines}
    rows = []
    for line in lines.lines(bid):
        priced = by_item.get(line.item_id)
        qty: Tracked = lines.tracked(line, "quantity")
        rows.append(
            (
                line.item_id,
                line.part,
                line.part_number,
                line.process,
                line.test_type,
                "" if qty.value is None else f"{qty.value.normalize():f}",
                "" if priced is None else _money(priced.per_part_rate),
                "" if priced is None else _money(priced.extended),
                line.lead_time,
            )
        )
    context = {
        "bid": bid,
        "quote": quote,
        "strategy": price.strategy.value if price.strategy else "",
        "price": _money(price.price),
        "rows": rows,
        "offeror": priceschedule.offeror(bid),
        "letterhead": priceschedule.letterhead(bid),
        "marking": banner(bid),
        "made": f"{timezone.localtime():%d %b %Y} by {by.get_full_name() or by.username}",
    }
    return render_to_string("servicequote/quote_letter_pdf.html", context)


def generate_quote_letter(bid: Bid, *, by: User) -> str:
    """The frozen GenerateQuoteLetter: refused unless every applicable T12-S check passed
    (and both 7.11 step 6 approvals are current); returns the stored file's ID."""
    lines.require_team(bid, by)
    found = blockers(bid)
    if found:
        raise QuoteRefused("the quote letter waits for: " + "; ".join(found))
    pdf = html_to_pdf(letter_html(bid, by=by))
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        stored = _store(bid, f"Quote_Letter_{bid.bid_no}.pdf", pdf, by)
    return str(stored.file_id)
