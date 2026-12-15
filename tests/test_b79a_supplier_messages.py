"""B79a: supplier invitations and reminders, sending and kept messages (design 7.9c, 5.6).
SAMPLE bids, suppliers, addresses and files only; email goes to Django's locmem outbox.

Done when: test_at_e36_supplier_message_sending and test_at_e37_supplier_message_content.
"""

import hashlib
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings as django_settings
from django.core import mail
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.utils import timezone
from test_b11a_signin import _account
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: PLC0414
from test_b22_quotes import _quote

from app.core import installsettings
from app.core.contracts import Role
from app.core.models import BidFile, User
from app.estimating import ethics, suppliermail
from app.estimating.models import (
    Bid,
    BidCategory,
    BidDeleteRefused,
    BidMessage,
    MessageFrozen,
    SubInvitation,
)
from app.estimating.suppliermail import Draft, MessageRefused

pytestmark = pytest.mark.django_db
PACKAGE = "SAMPLE 23 HVAC"


@pytest.fixture(autouse=True)
def files(settings: Any, tmp_path: Path) -> Path:
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    return tmp_path


def _smtp_on() -> None:
    admin, _ = _account("b79a-admin", role=Role.ADMINISTRATOR)
    installsettings.save_email(admin, "smtp.example.test", "25", "bids@example.test", "SAMPLE")


def _stored(bid: Bid, name: str, by: User, *categories: str) -> BidFile:
    """A real SAMPLE file on disk with its register row (the upload path is B13a's)."""
    data = f"SAMPLE {name}".encode()
    sha = hashlib.sha256(data).hexdigest()
    root = Path(str(django_settings.BIDSUITE_FILES_ROOT))
    (root / str(bid.bid_id)).mkdir(exist_ok=True)
    (root / str(bid.bid_id) / sha).write_bytes(data)
    return BidFile.objects.create(
        bid_ref=str(bid.bid_id), name=name, revision=1, sha256=sha, size=len(data),
        uploaded_by=str(by.pk), path=f"{bid.bid_id}/{sha}", categories=sorted(categories),
    )  # fmt: skip


def _invite(bid: Bid, team: Team, inv_id: str, vendor: str) -> SubInvitation:
    row = SubInvitation(bid=bid, invitation_id=inv_id, package=PACKAGE, vendor=vendor,
                        invited_on=date(2027, 1, 5), created_by=team.estimator)  # fmt: skip
    row.save()
    return row


def _setup(team: Team, bid_no: str) -> tuple[Bid, SubInvitation, SubInvitation]:
    bid = _bid(team, bid_no)
    quote = _stored(bid, "SAMPLE-quote-alpha.pdf", team.estimator)
    _quote(bid, team, "Q-001", quote.file_id, bidder="SAMPLE Alpha Supply",
           quote_ref="SAMPLE-AQ-17", original_amount="12345.67")  # fmt: skip
    alpha = _invite(bid, team, "INV-001", "SAMPLE Alpha Supply")
    bravo = _invite(bid, team, "INV-002", "SAMPLE Bravo Supply")
    return bid, alpha, bravo


def _draft(**kw: Any) -> Draft:
    values: dict[str, Any] = {
        "kind": "Invitation",
        "subject": "SAMPLE invitation to bid",
        "body": "SAMPLE: please quote package 23 HVAC by 2027-02-01.",
    }
    return Draft(**(values | kw))


def test_at_e36_supplier_message_sending(team: Team) -> None:
    """AT-E36 (7.9c): no message goes until an estimator on the bid team presses Send; each
    message goes to one supplier; every sent or scheduled message is kept with its bid, with
    hashed attachments, and the invitation is updated; a reminder stops when the invitation
    is marked responded or declined; without SMTP, Send is disabled."""
    bid, _alpha, bravo = _setup(team, "SAMPLE-B79A-E36")
    team.estimator.email = "estimator@example.test"
    team.estimator.save()
    drawing = _stored(bid, "SAMPLE-M-101.pdf", team.estimator)
    to = "bids@bravo.example.test"

    # Without SMTP Send is disabled, and nothing is stored or sent.
    with pytest.raises(MessageRefused, match="Send is disabled"):
        suppliermail.send(bid, bravo, to, _draft(), by=team.estimator)
    assert BidMessage.objects.count() == 0 and mail.outbox == []

    _smtp_on()
    # Only an estimator on the bid team sends; one address only, never copies.
    with pytest.raises(MessageRefused, match="estimator on the bid team") as refused:
        suppliermail.send(bid, bravo, to, _draft(), by=team.outsider)
    assert refused.value.status == 403
    with pytest.raises(MessageRefused, match="one supplier email address"):
        suppliermail.send(bid, bravo, f"{to}, alpha@example.test", _draft(), by=team.estimator)
    assert mail.outbox == []

    sent = suppliermail.send(
        bid, bravo, to, _draft(attachments=(drawing.file_id,)), by=team.estimator
    )
    assert len(mail.outbox) == 1
    email = mail.outbox[0]
    assert (email.to, email.cc, email.bcc) == ([to], [], [])
    assert email.from_email == "bids@example.test" and email.reply_to == ["estimator@example.test"]
    assert [a[0] for a in email.attachments] == ["SAMPLE-M-101.pdf"]
    stored = BidMessage.objects.get(pk=sent.pk)
    assert (stored.bid, stored.package, stored.vendor, stored.invitation_id) == (
        bid,
        PACKAGE,
        "SAMPLE Bravo Supply",
        "INV-002",
    )
    assert stored.attachments == [
        {"file_id": drawing.file_id, "name": "SAMPLE-M-101.pdf", "sha256": drawing.sha256}
    ]
    assert stored.server_response == "sent" and stored.sent_by == team.estimator
    assert stored.approved_by == team.estimator and stored.sent_at is not None
    bravo.refresh_from_db()
    assert (bravo.invited_on, bravo.method, bravo.contact) == (timezone.localdate(), "Email", to)

    # Never edited or deleted (model and trigger); sending again makes a new record.
    stored.body = "SAMPLE changed"
    with pytest.raises(MessageFrozen):
        stored.save()
    with pytest.raises(BidDeleteRefused):
        stored.delete()
    for sql in ("UPDATE bid_message SET body = 'x'", "DELETE FROM bid_message"):
        with pytest.raises((DatabaseError, IntegrityError)), transaction.atomic():
            _exec(sql)
    again = suppliermail.send(bid, bravo, to, _draft(), by=team.estimator)
    assert again.pk != sent.pk and len(suppliermail.sent_messages(bid)) == 2

    # Reminders: approved when scheduled, kept with their text until they go; stopped
    # for a supplier whose invitation is marked responded or declined.
    soon = timezone.now() + timedelta(days=2)
    remind = _draft(kind="Reminder", subject="SAMPLE reminder", body="SAMPLE: quotes due soon")
    kept = suppliermail.schedule_reminder(bid, bravo, to, remind, soon, by=team.estimator)
    assert kept.sent_at is None and kept.scheduled_at == soon and len(mail.outbox) == 2
    assert suppliermail.send_due(soon - timedelta(hours=1)) == []
    went = suppliermail.send_due(soon + timedelta(minutes=1))
    assert [(m.pk, m.server_response) for m in went] == [(kept.pk, "sent")]
    assert len(mail.outbox) == 3 and mail.outbox[2].subject == "SAMPLE reminder"

    later = suppliermail.schedule_reminder(bid, bravo, to, remind, soon, by=team.estimator)
    bravo.response, bravo.updated_by = "Declined", team.estimator
    bravo.decline_reason = "SAMPLE: no capacity"
    bravo.save()
    stopped = suppliermail.send_due(soon + timedelta(minutes=1))
    assert [(m.pk, m.cancel_reason) for m in stopped] == [(later.pk, "invitation marked Declined")]
    assert len(mail.outbox) == 3 and BidMessage.objects.get(pk=later.pk).sent_at is None
    with pytest.raises(MessageRefused, match="marked Declined"):
        suppliermail.schedule_reminder(bid, bravo, to, remind, soon, by=team.estimator)
    assert BidMessage.objects.filter(bid=bid).count() == 4


def _exec(sql: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(sql)


def test_at_e37_supplier_message_content(team: Team, files: Path) -> None:
    """AT-E37 (7.9c, 5.6): a message holding another supplier's price, quote number or name
    from the bid is refused; a CUI or Export-controlled file cannot be attached; an FCI file
    needs the Contracts Lead's allowance; on a CUI or Export-controlled bid, Send needs the
    no-CUI tick."""
    bid, _alpha, bravo = _setup(team, "SAMPLE-B79A-E37")
    _smtp_on()
    to = "bids@bravo.example.test"
    for leak in ("SAMPLE Alpha Supply came in lower", "match quote SAMPLE-AQ-17",
                 "beat 12,345.67 please"):  # fmt: skip
        with pytest.raises(MessageRefused, match=r"refused \(5\.6\)"):
            suppliermail.send(bid, bravo, to, _draft(body=leak), by=team.estimator)
    with pytest.raises(MessageRefused, match="another supplier's name"):
        suppliermail.send(bid, bravo, to, _draft(subject="Re SAMPLE Alpha Supply"),
                          by=team.estimator)  # fmt: skip
    assert BidMessage.objects.count() == 0 and mail.outbox == []

    # The 5.6 competitor-name flag applies: recorded on the message.
    ethics.add_competitor(bid, "SAMPLE Rival Mechanical", by=team.estimator)
    flagged = suppliermail.send(
        bid, bravo, to, _draft(body="SAMPLE Rival Mechanical is bidding too."), by=team.estimator
    )
    assert flagged.competitor_flags == ["SAMPLE Rival Mechanical"]

    cui = _stored(bid, "SAMPLE-cui.pdf", team.estimator, "CUI")
    itar = _stored(bid, "SAMPLE-itar.pdf", team.estimator, "Export-controlled")
    for row in (cui, itar):
        with pytest.raises(MessageRefused, match="never attached"):
            suppliermail.send(bid, bravo, to, _draft(attachments=(row.file_id,)),
                              by=team.estimator)  # fmt: skip
    fci = _stored(bid, "SAMPLE-fci.pdf", team.estimator, "FCI")
    with pytest.raises(MessageRefused, match="Contracts Lead must allow FCI"):
        suppliermail.send(bid, bravo, to, _draft(attachments=(fci.file_id,)), by=team.estimator)
    with pytest.raises(MessageRefused, match="only the bid's Contracts Lead"):
        suppliermail.allow_fci(bid, PACKAGE, by=team.estimator, reason="SAMPLE")
    suppliermail.allow_fci(bid, PACKAGE, by=team.lead, reason="SAMPLE: needed to quote")
    ok = suppliermail.send(bid, bravo, to, _draft(attachments=(fci.file_id,)), by=team.estimator)
    assert [a["name"] for a in ok.attachments] == ["SAMPLE-fci.pdf"]
    with pytest.raises(MessageRefused, match="not a current document"):
        suppliermail.send(bid, bravo, to, _draft(attachments=(999999,)), by=team.estimator)

    # A bid marked CUI: Send needs the no-CUI tick.
    BidCategory.objects.create(bid=bid, category="CUI", created_by=team.estimator)
    with pytest.raises(MessageRefused, match="holds no CUI"):
        suppliermail.send(bid, bravo, to, _draft(), by=team.estimator)
    ticked = suppliermail.send(bid, bravo, to, _draft(no_cui=True), by=team.estimator)
    assert ticked.no_cui_ticked and len(mail.outbox) == 3
