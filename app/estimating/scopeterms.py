"""Design 7.4f qualifications and quote flowdown exceptions, release check 15 (its automatic
part), and the 7.3b / 7.4e trade-package revisions and quote distribution log (B54b).
Records are written by the bid team through scope._save (change-logged, database refusals
→ GridInputError), as B54a's scope records.

TODO(design): 7.4f "Step 2 records, as a T1 row, whether the solicitation permits
exclusions, qualifications and substitutions": T1 (7.4c) has no column naming that row or
its answer, so scope_permission (extension) names the T1 Req ID and permits Yes / No /
Unknown. Check 15 counts disclosed exclusions and disclosed qualification rows of kind
Qualification or Substitution (the check's wording); Clarification and Assumption rows are
not counted. With something disclosed and no answer (or Unknown), the check is Not verified.
TODO(design): 7.3b gives revision P1 for packages released from a preliminary scope map and
"a new revision" when step 4's scope map differs, without labels: P<n> while only the
preliminary scope map exists, R<n> once step 4's scope map does. A person issues the new
revision when the scope map differs (no takeoff scope map to compare yet). Quotes against an
old revision are reported (revision_flags); whether they hold a gate is not stated.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import release, steps
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.models import (
    QUALIFICATION_KINDS,
    YES_NO_UNKNOWN,
    Bid,
    Exclusion,
    PackageRevision,
    Qualification,
    QuoteDistribution,
    QuoteFlowdownException,
    ScopePermission,
    TradePackage,
)
from app.estimating.release import latest_version
from app.estimating.scope import _one_of, _refuse, _save, _version

CHECK_ID = "15"  # "Exclusions, qualifications and substitutions only where … permits them"
COUNTED_KINDS = ("Qualification", "Substitution")


def add_qualification(
    bid: Bid,
    qual_id: str,
    kind: str,
    text: str,
    *,
    by: User,
    applies_to: str = "",
    bid_prime_id: Any = None,
    permitted_req_id: str | None = None,
    disclosed: bool = True,
) -> Qualification:
    """A qualification, clarification, assumption or substitution of the latest version."""
    _one_of(kind, QUALIFICATION_KINDS, "kind")
    values = {
        "kind": kind,
        "text": text,
        "applies_to": applies_to,
        "bid_prime_id": bid_prime_id,
        "permitted_req_id": permitted_req_id,
        "disclosed": disclosed,
    }
    keys = {"version": _version(bid), "qual_id": qual_id}
    row: Qualification = _save(Qualification, bid, by, keys, values)
    return row


def add_flowdown_exception(
    bid: Bid, level_id: str, req_id: str, exception: str, *, by: User
) -> QuoteFlowdownException:
    """A sub quote's exception to a T1 requirement (7.4f F-13)."""
    keys = {"level_id": level_id, "req_id": req_id}
    row: QuoteFlowdownException = _save(
        QuoteFlowdownException, bid, by, keys, {"exception": exception}
    )
    return row


def record_permission(bid: Bid, req_id: str, permits: str, *, by: User) -> ScopePermission:
    """The step 2 T1 row saying whether the solicitation permits exclusions, qualifications
    and substitutions, and its answer (Yes, No or Unknown)."""
    _one_of(permits, YES_NO_UNKNOWN, "permits")
    row: ScopePermission = _save(
        ScopePermission, bid, by, {}, {"req_id": req_id, "permits": permits}
    )
    return row


def disclosed(bid: Bid) -> list[str]:
    """What check 15 counts: disclosed exclusions and qualifications / substitutions."""
    excl = Exclusion.objects.filter(bid=bid, disclosed_in_package=True).order_by("exclusion_id")
    quals = Qualification.objects.filter(
        bid=bid, version=latest_version(bid), disclosed=True, kind__in=COUNTED_KINDS
    ).order_by("qual_id")
    return [f"exclusion {e.exclusion_id}" for e in excl] + [
        f"{q.kind.lower()} {q.qual_id}" for q in quals
    ]


def check15(bid: Bid) -> TestResult:
    """Release check 15, automatic part (7.4f F-5): a solicitation that does not permit them
    fails on any disclosed exclusion, qualification or substitution (AT-SC4)."""
    found = disclosed(bid)
    if not found:
        return TestResult.passed()
    permission = ScopePermission.objects.filter(bid=bid).first()
    if permission is None or permission.permits == "Unknown":
        return TestResult(
            Outcome.NOT_VERIFIED,
            (
                "whether the solicitation permits exclusions, qualifications and substitutions "
                "is Unknown (step 2 T1 row)",
            ),
        )
    if permission.permits == "No":
        return TestResult(
            Outcome.FAILED,
            tuple(
                f"the solicitation (T1 {permission.req_id}) does not permit it: {what} is disclosed"
                for what in found
            ),
        )
    return TestResult.passed()


def _package(bid: Bid, package_id: str) -> TradePackage:
    row = TradePackage.objects.filter(bid=bid, version=_version(bid), package_id=package_id)
    found = row.first()
    if found is None:
        raise _refuse("not a trade package of the latest bid version", "package")
    return found


def current_revision(package: TradePackage) -> PackageRevision | None:
    return (
        PackageRevision.objects.filter(
            bid_id=package.bid_id, version_id=package.version_id, package_id=package.package_id
        )
        .order_by("-seq")
        .first()
    )


def issue_revision(bid: Bid, package_id: str, *, by: User) -> str:
    """Release a trade package's next revision (7.3b): P1 from the preliminary scope map;
    a new revision when step 4's scope map differs. Quotes recorded against an earlier
    revision are flagged covers_revision = No until confirmed (AT-E12)."""
    package = _package(bid, package_id)
    if steps.OUTPUT_PROBES["scope_map"](bid):
        prefix = "R"
    elif steps.OUTPUT_PROBES["preliminary_scope_map"](bid):
        prefix = "P"
    else:
        raise _refuse("no scope map or preliminary scope map exists yet (7.3b)", "package")
    previous = current_revision(package)
    seq = previous.seq + 1 if previous else 1
    revision = f"{prefix}{seq}"
    keys = {"version": package.version, "package_id": package_id, "revision": revision}
    with transaction.atomic():
        _save(PackageRevision, bid, by, keys, {"seq": seq})
        stale = QuoteDistribution.objects.filter(
            bid=bid, package=package_id, quote_level_id__isnull=False
        ).exclude(package_revision=revision)
        with audit_context(person=str(by.pk), source="user"):
            for row in stale.exclude(covers_revision="No"):
                row.covers_revision, row.updated_by = "No", by
                row.save()
    return revision


def record_distribution(
    bid: Bid,
    package_id: str,
    recipient: str,
    *,
    by: User,
    sent_date: date | None = None,
    quote_level_id: str | None = None,
    covers_revision: str = "Unknown",
    released_by_approval_id: str | None = None,
) -> QuoteDistribution:
    """Who received the package's current revision (7.4e) and whether their quote covers
    it."""
    _one_of(covers_revision, YES_NO_UNKNOWN, "covers_revision")
    current = current_revision(_package(bid, package_id))
    if current is None:
        raise _refuse("the package has no released revision yet", "package")
    keys = {"package": package_id, "package_revision": current.revision, "recipient": recipient}
    values = {
        "sent_date": sent_date,
        "quote_level_id": quote_level_id,
        "covers_revision": covers_revision,
        "released_by_approval_id": released_by_approval_id,
    }
    row: QuoteDistribution = _save(QuoteDistribution, bid, by, keys, values)
    return row


def confirm_coverage(
    bid: Bid, package_id: str, recipient: str, level_id: str, *, by: User
) -> QuoteDistribution:
    """The recipient confirms the quote covers the package's current revision."""
    return record_distribution(
        bid, package_id, recipient, by=by, quote_level_id=level_id, covers_revision="Yes"
    )


def revision_flags(bid: Bid) -> list[str]:
    """Quotes against an old package revision that are not confirmed for the current one."""
    current: dict[str, str] = {}
    for r in PackageRevision.objects.filter(bid=bid, version=latest_version(bid)).order_by("seq"):
        current[r.package_id] = r.revision
    rows = list(QuoteDistribution.objects.filter(bid=bid, quote_level_id__isnull=False))
    confirmed = {
        (r.package, r.recipient)
        for r in rows
        if r.covers_revision == "Yes" and r.package_revision == current.get(r.package)
    }
    return [
        f"Quote {r.quote_level_id} from {r.recipient} is against {r.package} revision "
        f"{r.package_revision}, not {current.get(r.package) or 'Unknown'} (covers_revision No)"
        for r in sorted(rows, key=lambda r: (r.package, r.recipient, r.package_revision))
        if r.covers_revision == "No" and (r.package, r.recipient) not in confirmed
    ]


def load() -> None:
    """Called by apps.py: the automatic part of release check 15."""
    release.register_automatic(CHECK_ID, check15)
