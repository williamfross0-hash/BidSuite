"""Bid guarantee against the final offer: release check 6 (block B73b; design 7.10, 4D.4 E,
Appendix A check 6, AT-F2).

Appendix A: "Check 6 is computed in code from the bid-guarantee rule recorded in its T1 row (a
percentage of the bid price, a fixed sum, or a capped percentage) and the final offer; a rule
left Unknown fails the check, and the percentage or cap is a regulatory_check, never assumed.
Check 6 applies to every bid whose solicitation requires a bid guarantee". AT-F2: a guarantee
below the computed amount, or a rule left Unknown, blocks READY FOR AUTHORIZED SUBMISSION.

The rule is kept on the version's release_terms row (guarantee_req_id, guarantee_rule,
guarantee_pct, guarantee_sum, guarantee_cap; recorded with releaseterms.record_terms) and names
the T1 row it comes from. Build choices (B73b plan, standing approval 2026-12-14), each
TODO(design):
- 4D.6 has no columns for the rule and T1 none either (its 26 Word columns are fixed):
  extension columns on release_terms that name the T1 Req ID.
- "the final offer": the latest version's T10 bid form lines in the evaluated total, each to
  the cent; no line, or any Unknown line, leaves it Unknown (Options and Alternates not added).
- "the percentage or cap is a regulatory_check": a verified (regulatory.state) Threshold check
  of the latest version linked to the same T1 Req ID whose verified value is that number (a
  percent written as a percent, "20" or "20%"; a cap as an amount, "$" and "," ignored).
- The guarantee offered is the penal sum, or else the penal % of the final offer. The required
  amount rounds half-up to the cent; equal passes.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from app.estimating import regulatory, release, releaseterms
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.models import Bid, BidformLine, RegulatoryCheck, ReleaseTerms
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

CHECK_ID = releaseterms.SECURITY  # "06"
PERCENTAGE, FIXED_SUM, CAPPED = releaseterms.GUARANTEE_RULES
HUNDRED = Decimal(100)


def _tracked(row: object, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def money(t: Tracked) -> str:
    shown = t.to_cents()
    if shown.value is None:
        return str(t.marker.value)
    note = " (Not verified)" if t.marker is Marker.NOT_VERIFIED else ""
    return f"${shown.value:,}{note}"


def final_offer(bid: Bid) -> Tracked:
    """The latest version's T10 evaluated-total lines, each to the cent (TODO(design))."""
    version = releaseterms.latest_version(bid)
    lines = BidformLine.objects.filter(bid=bid, version=version, in_evaluated_total=True)
    found = total(_tracked(ln, "extended").to_cents() for ln in lines)
    if found.component_count == 0:
        return Tracked.unknown("no bid form (T10) lines")
    return found.as_tracked()


def _number(text: str) -> Decimal | None:
    cleaned = text.replace("$", "").replace(",", "").replace("%", "").strip()
    try:
        return Decimal(cleaned) if cleaned else None
    except InvalidOperation:
        return None


def verified(bid: Bid, req_id: str, number: Decimal) -> bool:
    """A verified Threshold regulatory_check of the latest version, linked to the T1 row,
    whose verified value is the number."""
    checks = RegulatoryCheck.objects.filter(
        bid=bid,
        version=releaseterms.latest_version(bid),
        subject_type="Threshold",
        req_id=req_id,
    ).select_related("baseline")
    current = regulatory.current_ids(bid)
    return any(
        _number(c.verified_value) == number and regulatory.state(c, current) == regulatory.VERIFIED
        for c in checks
    )


def _part(bid: Bid, row: ReleaseTerms, name: str, what: str, percent: bool) -> Tracked | str:
    """The rule's percentage, sum or cap, or the reason it cannot be used."""
    value = _tracked(row, name)
    if value.value is None or not value.usable:
        return f"bid guarantee {what} {value.marker.value or 'Not verified'}"
    if name == "guarantee_sum":
        return value  # the solicitation's fixed sum, cited in its T1 row
    number = value.value * HUNDRED if percent else value.value
    if not verified(bid, row.guarantee_req_id, number.normalize()):
        return (
            f"bid guarantee {what} Not verified: no verified Threshold regulatory_check on "
            f"T1 {row.guarantee_req_id} with that value (Appendix A check 6)"
        )
    return value


def required(bid: Bid, row: ReleaseTerms, offer: Tracked) -> tuple[Tracked, list[str]]:
    """The amount the rule requires on the final offer, or Unknown with the reasons."""
    rule = row.guarantee_rule
    if not rule:
        return Tracked.unknown("rule"), ["bid guarantee rule Unknown (Appendix A check 6)"]
    if not row.guarantee_req_id:
        return Tracked.unknown("T1"), ["bid guarantee rule names no T1 row (Appendix A check 6)"]
    parts: dict[str, Tracked] = {}
    reasons: list[str] = []
    wanted = {
        PERCENTAGE: [("guarantee_pct", "percentage", True)],
        FIXED_SUM: [("guarantee_sum", "fixed sum", False)],
        CAPPED: [("guarantee_pct", "percentage", True), ("guarantee_cap", "cap", False)],
    }[rule]
    for name, what, percent in wanted:
        found = _part(bid, row, name, what, percent)
        if isinstance(found, str):
            reasons.append(found)
        else:
            parts[name] = found
    if rule != FIXED_SUM and not offer.usable:
        reasons.append(f"final offer {offer.marker.value or 'Unknown'}: {offer.reason or ''}")
    if reasons:
        return Tracked.unknown("rule part"), reasons
    if rule == FIXED_SUM:
        return parts["guarantee_sum"].to_cents(), []
    amount = (parts["guarantee_pct"] * offer).to_cents()
    if rule == CAPPED and amount.ge(parts["guarantee_cap"]):
        amount = parts["guarantee_cap"].to_cents()
    return amount, []


def offered(row: ReleaseTerms, offer: Tracked) -> Tracked:
    """The guarantee given: the penal sum, or else the penal % of the final offer."""
    penal = _tracked(row, "penal_sum")
    if penal.value is not None:
        return penal
    pct = _tracked(row, "penal_pct")
    if pct.value is None:
        return Tracked.unknown("no penal sum")
    return (pct * offer).to_cents()


def problems(bid: Bid, row: ReleaseTerms | None) -> list[str]:
    """Check 6 reasons (empty = passes): B58b's inputs, then the guarantee against the rule."""
    reasons = releaseterms.security_missing(row)
    if reasons or row is None or row.security_required != "Yes":
        return reasons
    offer = final_offer(bid)
    amount, why = required(bid, row, offer)
    if why:
        return why
    given = offered(row, offer)
    if not given.usable:
        return [f"bid guarantee offered {money(given)}: {given.reason or 'not confirmed'}"]
    if not given.ge(amount):
        return [
            f"bid guarantee {money(given)} is below the {money(amount)} the "
            f"{row.guarantee_rule.lower()} rule (T1 {row.guarantee_req_id}) requires on the "
            f"final offer {money(offer)} (AT-F2)"
        ]
    return []


def check(bid: Bid) -> TestResult:
    reasons = problems(bid, releaseterms.terms(bid))
    return TestResult(Outcome.FAILED, tuple(reasons)) if reasons else TestResult.passed()


def load() -> None:
    """Called by apps.py after releaseterms.load(): check 6's automatic part (replaces
    B58b's inputs-only part, which it still includes)."""
    release.register_automatic(CHECK_ID, check)
