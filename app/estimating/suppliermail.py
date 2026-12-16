"""Supplier invitations and reminders: approved sending and kept messages (block B79a;
design 7.9c, 5.6, 4B email settings).

- Nothing leaves BidSuite until an estimator on the bid team presses Send: send() and
  schedule_reminder() are the only senders and need that person (steps._may_act Estimator).
- Each message goes to one supplier address, from the install's outbound address, with the
  estimator as reply-to; no copies. Without SMTP (install settings "No email") both refuse.
- Content (5.6): text naming another supplier's price, quote number or name from this bid is
  refused (ethics.foreign_supplier_content); competitor names are flagged on the record.
  Attachments are current files of the bid only; CUI and Export-controlled files never go;
  an FCI file goes only after the Contracts Lead allows FCI for the package (allow_fci). On
  a bid marked CUI or Export-controlled, the no-CUI tick is required.
- B79b2: the Contracts Lead records the bid's document transfer method (a new
  bid_transfer_method row each time; the latest wins; Unknown until recorded), and
  document_list() writes the line naming documents not attached and how they are available.
- Every sent or scheduled message is a bid_message row (never edited or deleted); a send
  updates the invitation's date, method and contact. send_due() sends reminders whose time
  came and cancels those whose invitation is marked Quoted or Declined.

Build choices (B79 plan, Bill's standing decision 2026-12-14), each TODO(design):
- 7.9c "responded or declined": the B3 responses Quoted and Declined ("No response" is
  not a response). A reminder whose text is refused when it is due is cancelled.
- "the invitation is updated": invited_on = the day sent, method "Email", contact = the
  address. The attachment hash is the register SHA-256, checked against the stored bytes.
- A message whose server refuses it is kept with the server's answer (sent_at stays empty);
  sending again makes a new record. The 5.6 competitor flag is recorded, not refused.
"""

from __future__ import annotations

import hashlib
import logging
import smtplib
from dataclasses import dataclass
from datetime import datetime

from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.contracts import Designation
from app.core.files import files_root
from app.core.installsettings import email_settings
from app.core.models import BidFile, User
from app.estimating import ethics, steps
from app.estimating.deadlines import _backend
from app.estimating.models import (
    MESSAGE_KINDS,
    Bid,
    BidCompetitor,
    BidMessage,
    BidTransferMethod,
    FciAllowance,
    SubInvitation,
)
from app.rules.categories import RESTRICTED, InformationCategory

log = logging.getLogger(__name__)
RESPONDED = ("Quoted", "Declined")
UNKNOWN = "Unknown"
UNKNOWN_METHOD = "a transfer method not yet recorded (Unknown)"
NO_EMAIL = "Send is disabled: no email server is set (Administration → Email). Copy the text."


class MessageRefused(Exception):
    """The message was not sent or scheduled; status is the HTTP status for a page."""

    def __init__(self, reason: str, status: int = 400) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


@dataclass(frozen=True)
class Draft:
    """The exact message the estimator reviewed. ai_call_id is set when EST-23 drafted it."""

    kind: str
    subject: str
    body: str
    attachments: tuple[int, ...] = ()
    no_cui: bool = False
    ai_call_id: str = ""


# B82b2 (11.2a, 6.3): a practice bid is never "used to send supplier messages".
PRACTICE_NO_MESSAGES = "a practice bid never sends supplier messages (11.2a)"


def may_send(bid: Bid, user: User) -> bool:
    return not bid.is_practice and steps._may_act(bid, str(user.pk), steps.ESTIMATOR)


def restricted_bid(bid: Bid) -> bool:
    marked = {c.category for c in bid.categories.all()}
    return any(c.value in marked for c in RESTRICTED)


def allow_fci(bid: Bid, package: str, *, by: User, reason: str) -> FciAllowance:
    """7.9c: the Contracts Lead allows files marked FCI on one package's messages."""
    if not steps._may_act(bid, str(by.pk), Designation.CONTRACTS_LEAD.value):
        raise MessageRefused("only the bid's Contracts Lead allows FCI files", 403)
    if not package.strip() or not reason.strip():
        raise MessageRefused("give the package and a reason")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=reason):
        found = FciAllowance.objects.filter(bid=bid, package=package).first()
        return found or FciAllowance.objects.create(
            bid=bid, package=package, reason=reason.strip(), created_by=by
        )


def transfer_method(bid: Bid) -> str:
    """7.9c: the bid's document transfer method, the latest recorded, or "Unknown"."""
    latest = bid.transfer_methods.order_by("-created_at", "-pk").first()
    return latest.method if latest else UNKNOWN


def record_transfer_method(bid: Bid, method: str, *, by: User, reason: str) -> BidTransferMethod:
    """B79b2: the Contracts Lead records how documents not attached are made available.
    A new row each time (the latest wins); earlier rows stay unchanged."""
    if not steps._may_act(bid, str(by.pk), Designation.CONTRACTS_LEAD.value):
        raise MessageRefused("only the bid's Contracts Lead records the transfer method", 403)
    if not method.strip() or not reason.strip():
        raise MessageRefused("give the transfer method and a reason")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=reason):
        return BidTransferMethod.objects.create(
            bid=bid, method=method.strip(), reason=reason.strip(), created_by=by
        )


def document_list(bid: Bid, listed: tuple[int, ...], attached: tuple[int, ...] = ()) -> str:
    """7.9c: the line naming chosen current documents that are not attached and saying they
    are available by the recorded transfer method (Unknown until recorded). The estimator
    reviews it in the text before Send; nothing is sent here."""
    rows = BidFile.objects.filter(
        bid_ref=str(bid.bid_id), superseded=False, file_id__in=set(listed) - set(attached)
    ).order_by("name")
    names = [f"{r.name} (revision {r.revision})" for r in rows]
    if not names:
        raise MessageRefused("tick the current documents to list that are not attached")
    method = transfer_method(bid)
    how = UNKNOWN_METHOD if method == UNKNOWN else method
    return f"These documents are not attached and are available by {how}: {'; '.join(names)}."


def _attachments(bid: Bid, package: str, ids: tuple[int, ...]) -> list[tuple[BidFile, bytes]]:
    found: list[tuple[BidFile, bytes]] = []
    fci = FciAllowance.objects.filter(bid=bid, package=package).exists()
    for file_id in ids:
        row = BidFile.objects.filter(bid_ref=str(bid.bid_id), file_id=file_id).first()
        if row is None or row.superseded:
            raise MessageRefused(f"file {file_id} is not a current document of this bid")
        marks = set(row.categories or [])
        if marks & {c.value for c in RESTRICTED}:
            raise MessageRefused(f"{row.name} is marked CUI or Export-controlled: never attached")
        if InformationCategory.FCI.value in marks and not fci:
            raise MessageRefused(
                f"{row.name} is marked FCI: the Contracts Lead must allow FCI for package "
                f"{package} first"
            )
        data = (files_root() / row.path).read_bytes()
        if hashlib.sha256(data).hexdigest() != row.sha256:
            raise MessageRefused(f"{row.name} does not match its register hash", 500)
        found.append((row, data))
    return found


def check(bid: Bid, invitation: SubInvitation, to: str, draft: Draft) -> list[str]:
    """The refusals for this message (empty = it may go); raises for attachment problems."""
    problems: list[str] = [PRACTICE_NO_MESSAGES] if bid.is_practice else []
    if draft.kind not in MESSAGE_KINDS:
        problems.append(f"kind must be one of {', '.join(MESSAGE_KINDS)}")
    if not draft.subject.strip() or not draft.body.strip():
        problems.append("a message needs a subject and text")
    try:
        validate_email(to.strip())
    except ValidationError:
        problems.append("give one supplier email address (no copies)")
    text = f"{draft.subject}\n{draft.body}"
    problems += [
        f"refused (5.6): the message holds {found}"
        for found in ethics.foreign_supplier_content(text, bid, invitation.vendor)
    ]
    if restricted_bid(bid) and not draft.no_cui:
        problems.append("tick that the message holds no CUI or export-controlled information")
    return problems


def _prepare(
    bid: Bid, invitation: SubInvitation, to: str, draft: Draft, by: User
) -> tuple[BidMessage, list[tuple[BidFile, bytes]]]:
    if bid.is_practice:
        raise MessageRefused(PRACTICE_NO_MESSAGES)
    if not may_send(bid, by):
        raise MessageRefused("only an estimator on the bid team sends supplier messages", 403)
    if not email_settings().enabled:
        raise MessageRefused(NO_EMAIL)
    problems = check(bid, invitation, to, draft)
    if problems:
        raise MessageRefused("; ".join(problems))
    files = _attachments(bid, invitation.package, draft.attachments)
    names = list(BidCompetitor.objects.filter(bid=bid).values_list("name", flat=True))
    message = BidMessage(
        bid=bid, package=invitation.package, vendor=invitation.vendor,
        invitation_id=invitation.invitation_id, kind=draft.kind, recipient=to.strip(),
        subject=draft.subject.strip(), body=draft.body, drafted_by_ai=bool(draft.ai_call_id),
        ai_call_id=draft.ai_call_id, no_cui_ticked=draft.no_cui,
        attachments=[{"file_id": r.file_id, "name": r.name, "sha256": r.sha256} for r, _ in files],
        competitor_flags=ethics._named(f"{draft.subject}\n{draft.body}", names),
        approved_by=by, approved_at=timezone.now(), created_by=by,
    )  # fmt: skip
    return message, files


def _deliver(message: BidMessage, files: list[tuple[BidFile, bytes]], by: User) -> BidMessage:
    """Send one stored message to its one address; record the answer and the invitation."""
    smtp = email_settings()
    email = EmailMessage(
        message.subject, message.body, smtp.outbound_address, [message.recipient],
        reply_to=[by.email] if by.email else None,
    )  # fmt: skip
    for row, data in files:
        email.attach(row.name, data, "application/octet-stream")
    try:
        _backend(smtp.server, smtp.port).send_messages([email])
    except smtplib.SMTPRecipientsRefused as refused:
        message.server_response, message.bounce = "refused", str(refused.recipients)
    except OSError as error:  # smtplib errors are OSErrors; the record stays
        log.warning("supplier message %s failed: %s", message.message_id, error)
        message.server_response = f"failed: {type(error).__name__}"
    else:
        now = timezone.now()
        message.server_response, message.sent_at, message.sent_by = "sent", now, by
        invitation = message.invitation
        invitation.invited_on = timezone.localdate(now)
        invitation.method, invitation.contact = "Email", message.recipient
        invitation.updated_by = by
        invitation.save()
    message.updated_by = by
    message.save()
    return message


def send(bid: Bid, invitation: SubInvitation, to: str, draft: Draft, *, by: User) -> BidMessage:
    """The estimator pressed Send on this exact message (7.9c)."""
    message, files = _prepare(bid, invitation, to, draft, by)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        message.save()
        return _deliver(message, files, by)


def schedule_reminder(
    bid: Bid, invitation: SubInvitation, to: str, draft: Draft, at: datetime, *, by: User
) -> BidMessage:
    """7.9c: a reminder approved when it is scheduled; it goes at `at` unless cancelled."""
    if draft.kind != "Reminder":
        raise MessageRefused("only a Reminder is scheduled")
    if at <= timezone.now():
        raise MessageRefused("a reminder is scheduled for a later time")
    if invitation.response in RESPONDED:
        raise MessageRefused(f"this invitation is marked {invitation.response}: no reminder")
    message, _files = _prepare(bid, invitation, to, draft, by)
    message.scheduled_at = at
    with audit_context(person=str(by.pk), source="user"):
        message.save()
    return message


def _cancel(message: BidMessage, reason: str) -> BidMessage:
    message.cancelled_at, message.cancel_reason = timezone.now(), reason
    message.save()
    return message


def send_due(now: datetime | None = None) -> list[BidMessage]:
    """Send every scheduled reminder whose time came; cancel those whose invitation is marked
    responded or declined, or whose text is now refused (the worker runs this)."""
    now = now or timezone.now()
    done: list[BidMessage] = []
    due = BidMessage.objects.filter(
        scheduled_at__lte=now, sent_at__isnull=True, cancelled_at__isnull=True,
        server_response="",
    ).select_related("bid", "approved_by")  # fmt: skip
    with audit_context(person="", source="system", reason="supplier reminder (7.9c)"):
        for message in due.order_by("scheduled_at", "message_id"):
            invitation = message.invitation
            if invitation.response in RESPONDED:
                done.append(_cancel(message, f"invitation marked {invitation.response}"))
                continue
            if not email_settings().enabled:
                continue  # waits until an email server is set
            draft = Draft(message.kind, message.subject, message.body, no_cui=message.no_cui_ticked)
            problems = check(message.bid, invitation, message.recipient, draft)
            if problems:
                done.append(_cancel(message, "; ".join(problems)))
                continue
            ids = tuple(int(a["file_id"]) for a in message.attachments)
            try:
                files = _attachments(message.bid, message.package, ids)
            except MessageRefused as refused:
                done.append(_cancel(message, refused.reason))
                continue
            with transaction.atomic():
                done.append(_deliver(message, files, message.approved_by))
    return done


def sent_messages(bid: Bid) -> list[BidMessage]:
    """The bid's Sent messages, by package and supplier, oldest first (7.9c)."""
    rows = BidMessage.objects.filter(bid=bid)
    return list(rows.order_by("package", "vendor", "created_at", "message_id"))
