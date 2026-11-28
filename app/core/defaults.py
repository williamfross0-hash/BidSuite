"""The Defaults page service (design 4D.3, Appendix B; B15a, plan approved 2026-11-28).

- A Setting is changed by an Administrator with a reason; it takes effect when saved.
- A Protected setting is requested by an Administrator with a reason and takes effect only
  when the Compliance Officer or an Administrator other than the requester approves it.
  The approver may decline it with a reason; the requester may withdraw it (plan Q6).
- A Build rule is read-only here (changed by a design revision and its build block).
- Every change is a new DefaultSetting version; the change log (B12a) records it with the
  person and reason. Nothing is edited in place or deleted.
- snapshot(at) gives every value in effect at a moment: the Bid block stores it when a bid
  starts, so a started bid keeps its values until refreshed (Q3, G-10; plan Q7).

TODO(design): Appendix B "or the designation named in 4D.3 for that setting": 4D.3 names
none per Appendix B row, so changeable_by is "Administrator" on every row (plan Q5).
TODO(design): Appendix B values are stored as the text Appendix B gives (plan Q3); the
blocks that use a default read it by ID.
B15c3a: a change to Q46 (make-or-buy approver) must name an existing designation (4D.3
"Designation must exist"); a leading "The", as in Appendix B's "The Bid Manager", is allowed.
"""

from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.db import transaction
from django.utils import timezone

from app.core.access import DbRoleTable, is_administrator
from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.defaults_register import ENTRIES, NO_DEFAULT, SAME_AS, Entry
from app.core.models import (
    DefaultChangeRequest,
    DefaultKind,
    DefaultSetting,
    RequestStatus,
)

ENTRY = {e.key: e for e in ENTRIES}
AnyUser = AbstractBaseUser | AnonymousUser


class DefaultRefused(Exception):
    """A refused Defaults page action; status is the HTTP status the page returns."""

    def __init__(self, reason: str, status: int = 400) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


@dataclass(frozen=True)
class Row:
    """One line of the Defaults page."""

    entry: Entry
    current: DefaultSetting
    same_as: str
    pending: DefaultChangeRequest | None


def _pid(user: AnyUser) -> str:
    return str(user.pk) if user.is_authenticated else ""


def can_view(user: AnyUser) -> bool:
    """Administrators, and Users holding the Compliance Officer designation (plan Q5)."""
    return is_administrator(user) or DbRoleTable().holds(_pid(user), Designation.COMPLIANCE_OFFICER)


def lookup(key: str) -> Entry:
    if key not in ENTRY:
        raise DefaultRefused(f"{key} is not an Appendix B default", 404)
    return ENTRY[key]


def _versions_at(at: datetime | None) -> dict[str, DefaultSetting]:
    moment = at or timezone.now()
    latest: dict[str, DefaultSetting] = {}
    for row in DefaultSetting.objects.filter(effective_from__lte=moment).order_by("version"):
        latest[row.key] = row
    return latest


def current(key: str, at: datetime | None = None) -> DefaultSetting:
    """The version of a default in effect at a moment (now by default)."""
    lookup(key)
    stored = SAME_AS.get(key, key)
    row = (
        DefaultSetting.objects.filter(key=stored, effective_from__lte=at or timezone.now())
        .order_by("-version")
        .first()
    )
    if row is None:
        raise DefaultRefused(f"{key} has no stored value (run the migrations)", 500)
    return row


def same_as(key: str) -> str:
    """The B.1 row whose value a B.2 row shares, or "" (plan Q4)."""
    return SAME_AS.get(key, "")


def value(key: str, at: datetime | None = None) -> str:
    return current(key, at).value


MAKE_OR_BUY = "Q46"  # Appendix B "Who approves make-or-buy?" (4D.3 "Make-or-buy approver")


def designation_named(text: str) -> Designation | None:
    """The designation a value names (one of the 4A eight, a leading "The" allowed), or None."""
    words = text.strip()
    if words[:4].lower() == "the ":
        words = words[4:].strip()
    return next((d for d in Designation if d.value.lower() == words.lower()), None)


def make_or_buy_approver(at: datetime | None = None) -> Designation:
    """The designation that approves make-or-buy (Q46; 7.4f trade_package)."""
    named = designation_named(value(MAKE_OR_BUY, at))
    if named is None:  # refused by change(); only an unchecked register text could reach here
        raise DefaultRefused(f"{MAKE_OR_BUY} does not name a designation", 409)
    return named


def snapshot(at: datetime | None = None) -> dict[str, str]:
    """Every Appendix B default's value in effect at a moment, by ID."""
    latest = _versions_at(at)
    return {e.key: latest[SAME_AS.get(e.key, e.key)].value for e in ENTRIES}


def history(key: str) -> list[DefaultSetting]:
    lookup(key)
    return list(DefaultSetting.objects.filter(key=SAME_AS.get(key, key)).order_by("-version"))


def listing() -> list[Row]:
    latest = _versions_at(None)
    pending = {r.key: r for r in DefaultChangeRequest.objects.filter(status=RequestStatus.PENDING)}
    rows = []
    for e in ENTRIES:
        stored = SAME_AS.get(e.key, e.key)
        rows.append(Row(e, latest[stored], SAME_AS.get(e.key, ""), pending.get(stored)))
    return rows


def no_default() -> tuple[str, ...]:
    """B.3: shown as "No default - enter a value"; their value is Unknown."""
    return NO_DEFAULT


def pending_requests() -> list[DefaultChangeRequest]:
    return list(
        DefaultChangeRequest.objects.filter(status=RequestStatus.PENDING).order_by("requested_at")
    )


def _new_version(
    key: str,
    new_value: str,
    changed_by: str,
    changed_at: datetime,
    reason: str,
    approved_by: str = "",
) -> DefaultSetting:
    now = timezone.now()
    old = DefaultSetting.objects.select_for_update().filter(key=key).order_by("-version").first()
    assert old is not None  # noqa: S101 (seeded by migration 0007)
    old.superseded_at = now
    old.save()
    return DefaultSetting.objects.create(
        key=key,
        version=old.version + 1,
        kind=old.kind,
        value=new_value,
        reset_value=old.reset_value,
        source_ref=old.source_ref,
        changeable_by=old.changeable_by,
        effective_from=now,
        changed_by=changed_by,
        changed_at=changed_at,
        reason=reason,
        approved_by=approved_by,
        approved_at=now if approved_by else None,
    )


def change(
    user: AnyUser, key: str, new_value: str, reason: str
) -> DefaultSetting | DefaultChangeRequest:
    """Change a Setting at once, or ask for a change to a Protected setting."""
    entry = lookup(key)
    if entry.kind == DefaultKind.BUILD_RULE:
        raise DefaultRefused(f"{key} is a build rule; design {entry.design} owns it", 403)
    if not is_administrator(user):
        raise DefaultRefused("only an Administrator changes a default", 403)
    new_value, reason = new_value.strip(), reason.strip()
    if not new_value:
        raise DefaultRefused("enter the new value")
    if not reason:
        raise DefaultRefused("a change needs a reason")
    if key == MAKE_OR_BUY and designation_named(new_value) is None:
        raise DefaultRefused(
            "the make-or-buy approver must be a designation: "
            + ", ".join(d.value for d in Designation)
            + " (4D.3)"
        )
    stored = SAME_AS.get(key, key)
    if new_value == current(stored).value:
        raise DefaultRefused("the new value is the same as the current value")
    me = _pid(user)
    with transaction.atomic(), audit_context(person=me, reason=reason):
        if entry.kind == DefaultKind.SETTING:
            return _new_version(stored, new_value, me, timezone.now(), reason)
        if DefaultChangeRequest.objects.filter(key=stored, status=RequestStatus.PENDING).exists():
            raise DefaultRefused(f"a change to {stored} is already waiting for approval", 409)
        return DefaultChangeRequest.objects.create(
            key=stored, value=new_value, reason=reason, requested_by=me
        )


def _pending(request_id: int) -> DefaultChangeRequest:
    req = DefaultChangeRequest.objects.select_for_update().filter(pk=request_id).first()
    if req is None:
        raise DefaultRefused("no such change request", 404)
    if req.status != RequestStatus.PENDING:
        raise DefaultRefused(f"this request is already {req.status.lower()}", 409)
    return req


def _decide(user: AnyUser, request_id: int) -> tuple[DefaultChangeRequest, str]:
    req = _pending(request_id)
    me = _pid(user)
    if not (is_administrator(user) or DbRoleTable().holds(me, Designation.COMPLIANCE_OFFICER)):
        raise DefaultRefused(
            "only the Compliance Officer or another Administrator decides a protected change", 403
        )
    if me == req.requested_by:
        raise DefaultRefused("the person who asked for a change cannot decide it", 403)
    return req, me


def approve(user: AnyUser, request_id: int) -> DefaultSetting:
    """Second-person approval: the requested value takes effect now."""
    with transaction.atomic():
        req, me = _decide(user, request_id)
        with audit_context(person=me, reason=req.reason):
            req.status, req.decided_by, req.decided_at = RequestStatus.APPROVED, me, timezone.now()
            req.save()
            return _new_version(
                req.key, req.value, req.requested_by, req.requested_at, req.reason, approved_by=me
            )


def decline(user: AnyUser, request_id: int, reason: str) -> DefaultChangeRequest:
    if not reason.strip():
        raise DefaultRefused("a decline needs a reason")
    with transaction.atomic():
        req, me = _decide(user, request_id)
        with audit_context(person=me, reason=reason.strip()):
            req.status, req.decided_by, req.decided_at = RequestStatus.DECLINED, me, timezone.now()
            req.decision_reason = reason.strip()
            req.save()
            return req


def withdraw(user: AnyUser, request_id: int) -> DefaultChangeRequest:
    with transaction.atomic():
        req = _pending(request_id)
        me = _pid(user)
        if me != req.requested_by or not is_administrator(user):
            raise DefaultRefused("only the person who asked for a change withdraws it", 403)
        with audit_context(person=me, reason="withdrawn by the requester"):
            req.status, req.decided_by, req.decided_at = RequestStatus.WITHDRAWN, me, timezone.now()
            req.save()
            return req
