"""Supplier message pages (block B79b1; design 7.9c, 5.6, 11.2a).

/bids/<uuid>/supplier-messages/ (bid_supplier_messages): the Supplier messages tab of the
Quotes page. Without ?package= it lists the bid's packages (from sub_invitation); with it,
the package's invitations, each with a compose form (kind, To, subject, text, attachments
from the bid's current documents with their categories, the no-CUI tick on a CUI or
Export-controlled bid, and "Send at" for a reminder). One main action, Send: with "Send at"
it schedules a Reminder (suppliermail.schedule_reminder), otherwise it sends at once
(suppliermail.send). Without SMTP the Send button is disabled and the text stays in the
form to copy (suppliermail.NO_EMAIL). A refusal is shown beside its form in words (400, or
403 when the person may not send). The Contracts Lead allows FCI files for the package
(form=fci, suppliermail.allow_fci).

B79b2: the Contracts Lead records the bid's document transfer method on this tab
(form=transfer, suppliermail.record_transfer_method; shown as Unknown until recorded). Each
compose form has a secondary button "Add document list" (action=doclist): it sends nothing
and shows the form again with suppliermail.document_list appended to the text, naming the
documents ticked "List" that are not attached and the recorded method, so the estimator
reviews the exact text before Send.

/bids/<uuid>/sent-messages/ (bid_sent_messages): every bid_message row by package and
supplier with its exact text, attachments with SHA-256, kind, approved and sent by and when,
a scheduled reminder until it goes, a cancelled reminder with its reason, the server
response and any bounce.

TODO(design): 7.9c "a package's Quotes page": the Quotes page is the T7 grid with tabs
(B55c1); the messages are its third tab, chosen by package name (?package=, free text as
sub_invitation.package). "Send at" is read in the bid's time zone (bid.due_tz).
"""

import uuid
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.core.installsettings import email_settings
from app.core.models import BidFile, User
from app.estimating import suppliermail
from app.estimating.models import MESSAGE_KINDS, Bid, FciAllowance, SubInvitation
from app.estimating.pages import _open_bid
from app.estimating.suppliermail import Draft, MessageRefused
from app.rules.categories import RESTRICTED

NEVER = {c.value for c in RESTRICTED}


def _send_at(bid: Bid, text: str) -> datetime | None:
    if not text.strip():
        return None
    try:
        return datetime.fromisoformat(text.strip()).replace(tzinfo=ZoneInfo(bid.due_tz))
    except ValueError as exc:
        raise MessageRefused("Send at: a date and time") from exc


def _post_message(bid: Bid, user: User, package: str, post: Any) -> str:
    invitation = SubInvitation.objects.filter(
        bid=bid, package=package, invitation_id=post.get("invitation", "")
    ).first()
    if invitation is None:
        raise MessageRefused("no such invitation on this package", 404)
    try:
        ids = tuple(int(i) for i in post.getlist("attach"))
    except ValueError as exc:
        raise MessageRefused("choose attachments from the bid's documents") from exc
    draft = Draft(
        kind=post.get("kind", ""), subject=post.get("subject", ""), body=post.get("body", ""),
        attachments=ids, no_cui=post.get("no_cui") == "yes",
    )  # fmt: skip
    to, at = post.get("to", ""), _send_at(bid, post.get("send_at", ""))
    if at is None:
        sent = suppliermail.send(bid, invitation, to, draft, by=user)
        if sent.sent_at is None:
            return f"Not sent to {sent.recipient}: the mail server answered {sent.server_response}."
        return f"Sent to {sent.recipient}."
    kept = suppliermail.schedule_reminder(bid, invitation, to, draft, at, by=user)
    return f"Reminder to {kept.recipient} scheduled; it is listed on Sent messages until it goes."


def _with_list(bid: Bid, post: Any) -> str:
    """The posted text with the document list line appended (nothing is sent)."""
    try:
        listed = tuple(int(i) for i in post.getlist("list"))
        attached = tuple(int(i) for i in post.getlist("attach"))
    except ValueError as exc:
        raise MessageRefused("choose documents from the bid's documents") from exc
    line = suppliermail.document_list(bid, listed, attached)
    body = post.get("body", "").rstrip()
    return f"{body}\n\n{line}" if body else line


def _forms(
    invitations: list[SubInvitation], post: Any, kept: str, body: str | None = None
) -> list[dict[str, Any]]:
    """One compose form per invitation; the kept form shows what was typed (body replaces
    the typed text after "Add document list")."""
    forms = []
    for inv in invitations:
        mine = post is not None and inv.invitation_id == kept
        forms.append({
            "inv": inv,
            "kind": post.get("kind", "") if mine else "Invitation",
            "to": post.get("to", "") if mine else (inv.contact if "@" in inv.contact else ""),
            "subject": post.get("subject", "") if mine else "",
            "body": (post.get("body", "") if body is None else body) if mine else "",
            "send_at": post.get("send_at", "") if mine else "",
            "attach": set(post.getlist("attach")) if mine else set(),
            "list": set(post.getlist("list")) if mine else set(),
        })  # fmt: skip
    return forms


@require_http_methods(["GET", "POST"])
def supplier_messages_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    package = request.GET.get("package", "")
    packages = sorted(set(bid.sub_invitations.values_list("package", flat=True)))
    if package and package not in packages:
        raise Http404
    errors: dict[str, str] = {}
    done, status, failed, body = "", 200, "", None
    form = request.POST.get("form", "")
    if request.method == "POST" and (package or form == "transfer"):
        try:
            if form == "transfer":
                reason = request.POST.get("reason", "")
                kept = suppliermail.record_transfer_method(
                    bid, request.POST.get("method", ""), by=user, reason=reason
                )
                done = f"Documents not attached are now available by {kept.method}."
            elif form == "fci":
                suppliermail.allow_fci(bid, package, by=user, reason=request.POST.get("reason", ""))
                done = f"FCI files may now be attached for package {package}."
            elif request.POST.get("action") == "doclist":
                failed, body = request.POST.get("invitation", ""), _with_list(bid, request.POST)
                done = "Document list added to the text. Review it, then press Send."
            else:
                done = _post_message(bid, user, package, request.POST)
        except MessageRefused as refused:
            failed = request.POST.get("invitation", "") or form
            errors[failed], status = refused.reason, refused.status
    invitations = list(
        SubInvitation.objects.filter(bid=bid, package=package).order_by("invitation_id")
    )
    files = BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False).order_by("name")
    context = {
        "bid": bid,
        "package": package,
        "packages": packages,
        "forms": _forms(invitations, request.POST if failed else None, failed, body),
        "files": [(f, bool(set(f.categories or []) & NEVER)) for f in files],
        "kinds": MESSAGE_KINDS,
        "restricted": suppliermail.restricted_bid(bid),
        "email_on": email_settings().enabled,
        "no_email": suppliermail.NO_EMAIL,
        "fci": FciAllowance.objects.filter(bid=bid, package=package).first(),
        "transfer": suppliermail.transfer_method(bid),
        "may_send": suppliermail.may_send(bid, user),
        "errors": errors,
        "done": done,
    }
    return render(request, "estimating/supplier_messages.html", context, status=status)


@require_http_methods(["GET"])
def sent_messages_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    _user, bid = opened
    rows = []
    for m in suppliermail.sent_messages(bid):
        if m.sent_at:
            state = "Sent"
        elif m.cancelled_at:
            state = f"Cancelled: {m.cancel_reason}"
        elif m.scheduled_at and not m.server_response:
            state = "Scheduled, not sent yet"
        else:
            state = "Not sent"
        rows.append({"m": m, "state": state})
    context = {"bid": bid, "rows": rows, "zone": bid.due_tz}
    return render(request, "estimating/sent_messages.html", context)
