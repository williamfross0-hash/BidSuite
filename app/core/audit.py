"""Audit log, change log and download log recording (design 6.1 change_log, 11.1 Audit,
Evidence; CLAUDE.md "Every write and download is logged").

- Every save and delete of a logged model writes change_log rows through Django's model
  signals: one row per changed field, with the person, source and reason taken from the
  current audit_context(). Logged models: every model of a BidSuite app (app.*), plus
  allauth's MFA authenticator and SSO account records (B12 plan Q4).
- record_event(): 11.1 audit events (sign-in, failures, lockout, break-glass use, account
  changes, Administrator actions and bid views).
- record_download(): every download, allowed or refused; the files block calls it.
- AuditMiddleware: each web request runs in one transaction, so a write whose log row
  fails is rolled back with it, and its audit context names the signed-in person.
- Each new log row is also written, after commit, as one JSON line on the bidsuite.audit
  logger (forwarded to the log collector by B12b).

TODO(design): bulk writes (QuerySet update, bulk_create, bulk_update) and raw SQL bypass
model signals and so the change log; app code must not use them on logged fields (B12 plan
Q4; enforced by a source scan in tests/test_b12a_audit.py).
TODO(design): 6.1 "checked per record type (9.2b)": 9.2b not read; record_type is the model
label and record_id the primary key, with no per-type check.
TODO(design): background jobs run outside a request: the background-jobs block must run each
job in transaction.atomic() and audit_context(source="system").
"""

import json
import logging
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from typing import Any

from django.apps import apps
from django.db import models, transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver
from django.http import HttpRequest, HttpResponse
from django.urls import Resolver404, resolve

from app.core.models import (
    AuditEvent,
    AuditKind,
    ChangeLog,
    DownloadLog,
    Outcome,
)

audit_log = logging.getLogger("bidsuite.audit")
security_log = logging.getLogger("bidsuite.security")

LOG_MODELS = frozenset({"core.ChangeLog", "core.AuditEvent", "core.DownloadLog"})
# 6.3 user_draft: "A draft changes no record, gate, status or log" (B83b).
UNLOGGED = frozenset({"core.UserDraft"})
# Third-party records that change an account's sign-in (B12 plan Q4).
EXTRA_LOGGED = frozenset({"mfa.Authenticator", "socialaccount.SocialAccount"})
# Values never written to the log: only "[redacted]" with changed / set.
REDACTED = {
    "core.User": frozenset({"password"}),
    "mfa.Authenticator": frozenset({"data"}),
    "socialaccount.SocialAccount": frozenset({"extra_data"}),
    "ai.AiMessage": frozenset({"text"}),  # B66 Ask AI text (10.6 1, 6); moved here by B29a
}
# Changes the sign-in events already record (B12 plan Q4).
EXCLUDED = {"core.User": frozenset({"last_login", "failed_sign_ins"})}
REDACTED_VALUE = "[redacted]"


@dataclass(frozen=True)
class AuditContext:
    """Who and what is behind the writes in progress (6.1 source and reason)."""

    person: Callable[[], str] | str = ""
    source: str = "system"
    reason: str = ""

    def person_id(self) -> str:
        return self.person() if callable(self.person) else self.person


_context: ContextVar[AuditContext] = ContextVar("bidsuite_audit", default=AuditContext())  # noqa: B039 (frozen)


@contextmanager
def audit_context(
    *, person: Callable[[], str] | str | None = None, source: str | None = None, reason: str = ""
) -> Iterator[AuditContext]:
    """Set the person, source and reason for the change_log rows written inside the block.

    Values left out are taken from the enclosing context.
    """
    outer = _context.get()
    ctx = AuditContext(
        person=outer.person if person is None else person,
        source=outer.source if source is None else source,
        reason=reason or outer.reason,
    )
    token = _context.set(ctx)
    try:
        yield ctx
    finally:
        _context.reset(token)


def is_logged(model: type[models.Model]) -> bool:
    """Whether writes to this model go to the change log."""
    meta = model._meta
    if meta.abstract or meta.proxy or meta.apps is not apps or meta.label in LOG_MODELS | UNLOGGED:
        return False
    if meta.label in EXTRA_LOGGED:
        return True
    return apps.get_app_config(meta.app_label).name.startswith("app.")


def _emit(log: str, row: models.Model, fields: Mapping[str, Any]) -> None:
    payload = {"log": log, "id": row.pk, **fields}
    line = json.dumps(payload, default=str, sort_keys=True)
    transaction.on_commit(lambda: audit_log.info(line))


def _value(model: models.Model, field: models.Field[Any, Any]) -> str | None:
    raw = field.value_from_object(model)
    return None if raw is None else field.value_to_string(model)


def _changes(
    instance: models.Model, old: models.Model | None, only: frozenset[str] | None
) -> list[tuple[str, str | None, str | None]]:
    label = instance._meta.label
    redacted = REDACTED.get(label, frozenset())
    excluded = EXCLUDED.get(label, frozenset())
    rows: list[tuple[str, str | None, str | None]] = []
    for field in instance._meta.concrete_fields:
        if field.name in excluded or (only is not None and field.name not in only):
            continue
        before = None if old is None else _value(old, field)
        after = _value(instance, field)
        if old is not None and before == after:
            continue
        if field.name in redacted:
            before = None if before is None else REDACTED_VALUE
            after = REDACTED_VALUE + (" set" if old is None else " changed")
        rows.append((field.name, before, after))
    return rows


def _write_changes(instance: models.Model, rows: list[tuple[str, str | None, str | None]]) -> None:
    ctx = _context.get()
    common = {
        "person": ctx.person_id(),
        "record": str(instance)[:200],
        "reason": ctx.reason,
        "source": ctx.source,
        "bid_id": str(getattr(instance, "audit_bid_ref", "") or ""),
        "record_type": instance._meta.label,
        "record_id": str(instance.pk),
    }
    for field, old, new in rows:
        row = ChangeLog.objects.create(field=field, old=old, new=new, **common)
        _emit("change", row, {**common, "field": field, "old": old, "new": new})


@receiver(pre_save, dispatch_uid="bidsuite_audit_pre_save")
def _remember_old(sender: type[models.Model], instance: models.Model, **kwargs: Any) -> None:
    if not is_logged(sender) or instance._state.adding or instance.pk is None:
        return
    instance._bidsuite_audit_old = sender._base_manager.filter(pk=instance.pk).first()  # type: ignore[attr-defined]


@receiver(post_save, dispatch_uid="bidsuite_audit_post_save")
def _log_save(
    sender: type[models.Model], instance: models.Model, created: bool, **kwargs: Any
) -> None:
    if not is_logged(sender):
        return
    old = None if created else getattr(instance, "_bidsuite_audit_old", None)
    update_fields = kwargs.get("update_fields")
    only = None if update_fields is None else frozenset(update_fields)
    _write_changes(instance, _changes(instance, old, only))


@receiver(post_delete, dispatch_uid="bidsuite_audit_post_delete")
def _log_delete(sender: type[models.Model], instance: models.Model, **kwargs: Any) -> None:
    if is_logged(sender):
        _write_changes(instance, [("(deleted)", str(instance)[:200], None)])


def record_event(
    kind: AuditKind,
    message: str,
    *,
    person: object = "",
    outcome: Outcome = Outcome.ALLOWED,
    detail: Mapping[str, Any] | None = None,
    warning: bool = False,
) -> AuditEvent:
    """Write one 11.1 audit event. message also goes to the bidsuite.security log line."""
    fields = {
        "kind": kind.value,
        "person": "" if person in ("", None) else str(person),
        "outcome": outcome.value,
        "detail": dict(detail or {}),
    }
    row = AuditEvent.objects.create(**fields)
    _emit("audit", row, {**fields, "at": row.at.isoformat()})
    security_log.log(logging.WARNING if warning else logging.INFO, message)
    return row


def record_download(
    person: object,
    file_ref: str,
    *,
    allowed: bool,
    bid_id: str = "",
    detail: Mapping[str, Any] | None = None,
) -> DownloadLog:
    """Write one download-log row. Call it for every download, before the file is sent,
    and for every refused download (11.1 "every ... download logged")."""
    fields = {
        "person": "" if person in ("", None) else str(person),
        "file_ref": file_ref,
        "bid_id": bid_id,
        "outcome": (Outcome.ALLOWED if allowed else Outcome.REFUSED).value,
        "detail": dict(detail or {}),
    }
    row = DownloadLog.objects.create(**fields)
    _emit("download", row, {**fields, "at": row.at.isoformat()})
    return row


def _request_person(request: HttpRequest) -> Callable[[], str]:
    def person() -> str:
        user = getattr(request, "user", None)
        return str(user.pk) if user is not None and user.is_authenticated else ""

    return person


type View = Callable[..., HttpResponse]


class AuditMiddleware:
    """Runs after AuthenticationMiddleware. One transaction per request (writes and their
    log rows commit or roll back together); the signed-in person is read at each write.

    TODO(design): a streamed download response is sent after the transaction ends; the files
    block must call record_download() before it returns the response.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        with audit_context(person=_request_person(request), source="web"):
            if _non_atomic(request):
                return self.get_response(request)
            with transaction.atomic():
                return self.get_response(request)


def commit_as_it_goes(*actions: str) -> Callable[[View], View]:
    """For a page whose POST waits for an AI answer (B145, BS-046): with one of these values
    in "action", the request has no transaction of its own, so what is written before the wait
    is committed and holds no lock on the bid. Every other request stays one transaction."""

    def wrap(view: View) -> View:
        @wraps(view)
        def page(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
            if request.method == "POST" and request.POST.get("action", "") in actions:
                return view(request, *args, **kwargs)
            with transaction.atomic():
                return view(request, *args, **kwargs)

        return transaction.non_atomic_requests(page)

    return wrap


def _non_atomic(request: HttpRequest) -> bool:
    """A view marked with Django's transaction.non_atomic_requests (for example /healthz)."""
    try:
        view = resolve(request.path_info).func
    except Resolver404:
        return False
    return "default" in getattr(view, "_non_atomic_requests", set())
