"""9.8a package terms and payment terms, and release check 14 (block B75c; AT-P23, AT-P24).

9.8a: each package gets a package_terms record (form used, supplier exceptions, a back-to-back
checklist of the 7.4h items plus changes and schedule, and payment terms compared with the
prime's payment clauses). "A material item that is Different or Unknown needs a Contracts Lead
approval with a reason and a T9 risk row before 9.8 check 14 passes."

- record_terms(): the bid team records the package's form and payment terms (days, retainage,
  release conditions) beside the prime's payment clause (its T1 row, the most days the prime
  allows for paying a sub, the most retainage it allows). It seeds the 12 checklist rows
  (the prime's value copied from the 7.4h answer where the bid has one) and works out rows 5
  (payment terms) and 6 (retainage) from the numbers: Match, Different (a conflict, flagged)
  or Unknown (a side is Unknown, never read as 0).
- set_item(): a person sets one row's values, result, materiality and reason (Not applicable
  needs a reason). Any change voids an earlier approval of that row.
- approve(): only a Contracts Lead, with a reason, on a Different or Unknown row; opens (once)
  the T9 risk row R-PT-<package>-<NN>. The approval is its own record (never edited).
- add_exception(): a supplier exception with its decision; the decider is the person.
- check14(): no record = Not verified; otherwise Fail while a row blocks, else Pass. A row
  blocks when its result is Different or Unknown, it is not approved, and it is material
  (material Unknown counts as material; rows 5 and 6 always count: "the payment terms
  consistent with the prime's payment clauses").
- payment_obligations(): the package's payment days, retainage and flag for the ERP export.

TODO(design): 9.8a names the prime's value for payment but gives no comparison rule: a package
conflicts when its payment days exceed the days the prime allows for paying a sub, or its
retainage exceeds the retainage the prime allows (the prime's figures are typed from the T1
row; 4D.4 gives no field for them). Pay-when-paid and pay-if-paid stay text on row 5.
TODO(design): 9.8a does not say which checklist items are material or who sets it: the bid team
sets Y or N per row (default Unknown, blocking). It gives no evidence file for the approval:
optional here. "Changes" and "schedule" are rows 11 and 12.
TODO(design): 9.8a does not say whether an exception's decision feeds check 14: it does not.
"""

import re
import uuid

from django.db import transaction

from app.core.access import DbRoleTable
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.models import User
from app.estimating.capture import latest_version
from app.estimating.models import Bid, ComplianceReq, ContractTerm, Risk
from app.estimating.statelocal import ITEMS as TERMS_ITEMS
from app.estimating.transitions import file_of
from app.purchasing.flowdowns import _open
from app.purchasing.models import (
    PackageTerms,
    PoPackage,
    TermsApproval,
    TermsDecision,
    TermsException,
    TermsForm,
    TermsItem,
    TermsResult,
)
from app.rules.tracked import Tracked

SOURCE = "Package terms"  # change_log source (6.1)
ITEMS: tuple[str, ...] = (
    *TERMS_ITEMS,
    "changes",
    "schedule",
)  # 7.4h items, then changes + schedule
PAYMENT_ROW, RETAINAGE_ROW = 5, 6
ALWAYS_COUNT = frozenset({PAYMENT_ROW, RETAINAGE_ROW})
NO_RECORD = "no package terms recorded (9.8a)"
UNKNOWN_TEXT = "Unknown"  # a Tracked value with no number reads Unknown, never 0 (5.1)
_EXC = re.compile(r"^EXC-(\d+)$")
_APP = re.compile(r"^TAP-(\d+)$")


class TermsRefused(ValueError):
    """A record, row, exception or approval was refused; the message says why."""


def _package(bid: Bid, package_id: str) -> PoPackage:
    package = PoPackage.objects.filter(bid=bid, package_id=package_id).first()
    if package is None:
        raise TermsRefused(f"{package_id} is not a package of this bid")
    return package


def terms(bid_id: uuid.UUID, package_id: str) -> PackageTerms | None:
    return PackageTerms.objects.filter(bid_id=bid_id, package_id=package_id).first()


def items(bid_id: uuid.UUID, package_id: str) -> list[TermsItem]:
    return list(TermsItem.objects.filter(bid_id=bid_id, package_id=package_id).order_by("seq"))


def _t(row: PackageTerms, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _shown(value: Tracked) -> str:
    return UNKNOWN_TEXT if value.value is None else f"{value.value.normalize():f}"


def compare(package: Tracked, prime: Tracked) -> TermsResult:
    """Unknown on either side is Unknown; a figure above the prime's limit is Different."""
    if package.value is None or prime.value is None:
        return TermsResult.UNKNOWN
    return TermsResult.DIFFERENT if package.value > prime.value else TermsResult.MATCH


def _seed(bid: Bid, package_id: str, user: User) -> None:
    have = set(
        TermsItem.objects.filter(bid=bid, package_id=package_id).values_list("seq", flat=True)
    )
    answers = {t.seq: t for t in ContractTerm.objects.filter(bid=bid)}
    for seq, item in enumerate(ITEMS, start=1):
        if seq in have:
            continue
        term = answers.get(seq) if seq <= len(TERMS_ITEMS) else None
        TermsItem.objects.create(
            bid=bid, package_id=package_id, seq=seq, item=item, created_by=user,
            prime_value=term.answer if term else "", prime_source=term.citation if term else "",
            material=term.material if term else "Unknown",
        )  # fmt: skip


def _payment_rows(bid: Bid, row: PackageTerms, user: User) -> None:
    """Rows 5 and 6 are worked out from the numbers (a person's change voids an approval)."""
    pairs = (
        (PAYMENT_ROW, _t(row, "payment_days"), _t(row, "prime_payment_days"), "days"),
        (RETAINAGE_ROW, _t(row, "retainage_pct"), _t(row, "prime_retainage_pct"), "% retainage"),
    )
    for seq, mine, prime, unit in pairs:
        item = TermsItem.objects.get(bid=bid, package_id=row.package_id, seq=seq)
        new = (compare(mine, prime).value, f"{_shown(mine)} {unit}", f"{_shown(prime)} {unit}",
               "package payment terms", row.prime_req_id or "")  # fmt: skip
        old = (item.result, item.package_value, item.prime_value, item.package_source,
               item.prime_source)  # fmt: skip
        if new == old:
            continue  # unchanged: an earlier approval stays
        (
            item.result,
            item.package_value,
            item.prime_value,
            item.package_source,
            item.prime_source,
        ) = new
        item.reason, item.source, item.updated_by = "", "Manual", user
        item.save()


def record_terms(
    bid_id: uuid.UUID,
    package_id: str,
    *,
    by: str,
    form_used: TermsForm,
    payment_days: Tracked,
    retainage_pct: Tracked,
    retainage_release: str = "",
    prime_req_id: str = "",
    prime_payment_days: Tracked,
    prime_retainage_pct: Tracked,
) -> PackageTerms:
    """Record (or update) the package's terms and payment terms; flags a conflict (AT-P24)."""
    bid, user = _open(bid_id, by)
    _package(bid, package_id)
    form = TermsForm(form_used)
    if prime_req_id and not ComplianceReq.objects.filter(bid=bid, req_id=prime_req_id).exists():
        raise TermsRefused(f"{prime_req_id} is not a T1 row of this bid")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        row = terms(bid_id, package_id) or PackageTerms(
            bid=bid, package_id=package_id, created_by=user
        )
        row.form_used, row.retainage_release = form.value, retainage_release.strip()
        row.prime_req_id = prime_req_id or None
        for name, value in (
            ("payment_days", payment_days),
            ("retainage_pct", retainage_pct),
            ("prime_payment_days", prime_payment_days),
            ("prime_retainage_pct", prime_retainage_pct),
        ):
            setattr(row, name, value)
        row.updated_by = user
        row.save()
        _seed(bid, package_id, user)
        _payment_rows(bid, row, user)
        return row


def set_item(
    bid_id: uuid.UUID,
    package_id: str,
    seq: int,
    *,
    by: str,
    result: TermsResult,
    prime_value: str | None = None,
    prime_source: str | None = None,
    package_value: str | None = None,
    package_source: str | None = None,
    material: str | None = None,
    reason: str = "",
    source: str = "Manual",
) -> TermsItem:
    """A person sets one checklist row (rows 5 and 6 also by record_terms); voids its approval.
    source is Manual, or PUR-07 for a row the Contracts Lead accepted from the AI (B75d)."""
    bid, user = _open(bid_id, by)
    if terms(bid_id, package_id) is None:
        raise TermsRefused(NO_RECORD)
    item = TermsItem.objects.filter(bid=bid, package_id=package_id, seq=seq).first()
    if item is None:
        raise TermsRefused(f"no checklist row {seq} on {package_id}")
    outcome = TermsResult(result)
    if outcome is TermsResult.NOT_APPLICABLE and not reason.strip():
        raise TermsRefused("Not applicable needs its reason (5.1)")
    if material is not None and material not in ("Y", "N", "Unknown"):
        raise TermsRefused("material is Y, N or Unknown")
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason.strip()):
        for name, value in (("prime_value", prime_value), ("prime_source", prime_source),
                            ("package_value", package_value), ("package_source", package_source),
                            ("material", material)):  # fmt: skip
            if value is not None:
                setattr(item, name, value)
        item.result, item.reason, item.source, item.updated_by = (
            outcome.value, reason.strip(), source, user)  # fmt: skip
        item.save()
    return item


def _next(model: type[TermsApproval] | type[TermsException], pattern: re.Pattern[str],
          prefix: str, field: str, bid_id: uuid.UUID) -> str:  # fmt: skip
    ids = model.objects.filter(bid_id=bid_id).values_list(field, flat=True)
    numbers = [int(m.group(1)) for i in ids if (m := pattern.match(i))]
    return f"{prefix}{max(numbers, default=0) + 1:04d}"


def add_exception(
    bid_id: uuid.UUID, package_id: str, *, by: str, clause: str, summary: str,
    decision: TermsDecision,
) -> TermsException:  # fmt: skip
    """A supplier exception with its decision; the person who decided is on the row."""
    bid, user = _open(bid_id, by)
    _package(bid, package_id)
    decided = TermsDecision(decision)
    if not clause.strip() or not summary.strip():
        raise TermsRefused("give the clause and a summary of the exception")
    with transaction.atomic(), audit_context(person=by, source=SOURCE):
        return TermsException.objects.create(
            bid=bid, exception_id=_next(TermsException, _EXC, "EXC-", "exception_id", bid_id),
            package_id=package_id, clause=clause.strip(), summary=summary.strip(),
            decision=decided.value, created_by=user,
        )  # fmt: skip


def _risk(bid: Bid, package_id: str, item: TermsItem, user: User, reason: str) -> str:
    """The T9 risk row for a difference (7.4h style): unpriced, material."""
    risk_id = f"R-PT-{package_id}-{item.seq:02d}"
    if Risk.objects.filter(bid=bid, risk_id=risk_id).exists():
        return risk_id
    risk = Risk(
        bid=bid, version=latest_version(bid), risk_id=risk_id,
        description=f"Package {package_id} terms differ from the prime: {item.item}",
        category="Package terms",
        basis=f"9.8a back-to-back checklist, {item.result}: {reason}",
        owner=user, material="Y", created_by=user,
    )  # fmt: skip
    for name in ("low", "likely", "high", "carried"):
        setattr(risk, name, Tracked.unknown("not priced yet (9.8a package terms)"))
    risk.save()
    return risk_id


def approve(
    bid_id: uuid.UUID, package_id: str, seq: int, *, by: str, reason: str,
    evidence_file_id: str | None = None,
) -> TermsApproval:  # fmt: skip
    """The Contracts Lead approves one Different or Unknown row, with a reason and a T9 row."""
    bid, user = _open(bid_id, by)
    if not DbRoleTable().holds(str(user.pk), Designation.CONTRACTS_LEAD.value):
        raise TermsRefused("only a Contracts Lead approves a package-terms difference")
    item = TermsItem.objects.filter(bid=bid, package_id=package_id, seq=seq).first()
    if item is None:
        raise TermsRefused(f"no checklist row {seq} on {package_id}")
    if item.result not in (TermsResult.DIFFERENT.value, TermsResult.UNKNOWN.value):
        raise TermsRefused(f"row {seq} is {item.result}: there is no difference to approve")
    if not reason.strip():
        raise TermsRefused("give the reason for approving the difference")
    evidence = file_of(bid, evidence_file_id) if evidence_file_id else None
    if evidence_file_id and evidence is None:
        raise TermsRefused("the evidence must be a current file of this bid")
    with transaction.atomic(), audit_context(person=by, source=SOURCE, reason=reason.strip()):
        return TermsApproval.objects.create(
            bid=bid, approval_id=_next(TermsApproval, _APP, "TAP-", "approval_id", bid_id),
            package_id=package_id, seq=seq, reason=reason.strip(),
            risk_id=_risk(bid, package_id, item, user, reason.strip()),
            designation=Designation.CONTRACTS_LEAD.value, evidence=evidence, created_by=user,
        )  # fmt: skip


def approved(item: TermsItem) -> bool:
    """An approval holds only if made after the row's last change."""
    return TermsApproval.objects.filter(
        bid_id=item.bid_id, package_id=item.package_id, seq=item.seq,
        created_at__gt=item.updated_at,
    ).exists()  # fmt: skip


def blocking(bid_id: uuid.UUID, package_id: str) -> list[str]:
    out = []
    for item in items(bid_id, package_id):
        if item.result not in (TermsResult.DIFFERENT.value, TermsResult.UNKNOWN.value):
            continue
        if item.material == "N" and item.seq not in ALWAYS_COUNT:
            continue
        if not approved(item):
            what = "conflicts with the prime's payment clause" if (
                item.seq in ALWAYS_COUNT and item.result == TermsResult.DIFFERENT.value
            ) else item.result  # fmt: skip
            out.append(f"{item.item}: {what}; needs the Contracts Lead's approval")
    return out


def check14(bid_id: uuid.UUID, package_id: str) -> tuple[str, list[str]]:
    """Release check 14 (9.8): ("Not verified" | "Fail" | "Pass", reasons)."""
    if terms(bid_id, package_id) is None:
        return "Not verified", [NO_RECORD]
    reasons = blocking(bid_id, package_id)
    return ("Fail", reasons) if reasons else ("Pass", [])


def payment_obligations(bid_id: uuid.UUID, package_id: str) -> tuple[str, ...]:
    """The package's payment obligations for the ERP export (9.8a, 4B): terms form, payment
    days, retainage %, release conditions, and the comparison with the prime."""
    row = terms(bid_id, package_id)
    if row is None:
        return (f"{UNKNOWN_TEXT} – no package terms",) + ("",) * 4
    rows = {i.seq: i for i in items(bid_id, package_id)}
    flags = []
    for seq in (PAYMENT_ROW, RETAINAGE_ROW):
        item = rows.get(seq)
        if item is not None:
            flags.append(f"{item.item.split(',')[0]}: {item.result}" + (
                " (approved)" if approved(item) else ""))  # fmt: skip
    days, pct = _shown(_t(row, "payment_days")), _shown(_t(row, "retainage_pct"))
    return (row.form_used, days, pct, row.retainage_release, "; ".join(flags))
