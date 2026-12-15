"""B79b2: the document transfer method, the "available by" document list, the
send_supplier_reminders command and the B8 record pack's messages (design 7.9c, 7.9b B8,
11.2a). SAMPLE bids, suppliers, addresses and files only; email goes to Django's locmem
outbox.

Done when: the transfer method is Unknown until the Contracts Lead records it (others are
refused), the document list line names the method (Unknown before), the command sends a due
reminder and cancels one whose invitation is Declined, and the B8 pack lists the messages.
"""

import csv
import hashlib
import html
import io
import zipfile
from datetime import timedelta
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from django.core import mail
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.utils import timezone
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import team as team  # noqa: PLC0414
from test_b79a_supplier_messages import PACKAGE, _draft, _setup, _smtp_on, _stored

from app.estimating import recordpack, suppliermail
from app.estimating.models import BidMessage, BidTransferMethod, TransferChangeRefused
from app.estimating.suppliermail import MessageRefused

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def files(settings: Any, tmp_path: Path) -> Path:
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    return tmp_path


def _url(bid_id: object) -> str:
    return f"/bids/{bid_id}/supplier-messages/?package={PACKAGE.replace(' ', '+')}"


def test_b79b2_transfer_method_unknown_until_recorded(team: Team) -> None:
    bid, _alpha, _bravo = _setup(team, "SAMPLE-B79B2-TM")
    assert suppliermail.transfer_method(bid) == "Unknown"
    with pytest.raises(MessageRefused) as refused:
        suppliermail.record_transfer_method(bid, "SAMPLE portal", by=team.estimator, reason="x")
    assert refused.value.status == 403 and BidTransferMethod.objects.count() == 0

    client = _client(team.estimator, team.estimator_secret)
    page = client.get(_url(bid.bid_id)).content.decode()
    assert 'id="transfer"' in page and "<strong>Unknown</strong>" in page
    denied = client.post(_url(bid.bid_id), {"form": "transfer", "method": "SAMPLE", "reason": "x"})
    assert denied.status_code == 403
    assert "only the bid's Contracts Lead" in html.unescape(denied.content.decode())

    lead = _client(team.lead, team.lead_secret)
    blank = lead.post(_url(bid.bid_id), {"form": "transfer", "method": "SAMPLE", "reason": ""})
    assert blank.status_code == 400 and suppliermail.transfer_method(bid) == "Unknown"
    first = {"form": "transfer", "method": "SAMPLE secure file share", "reason": "SAMPLE"}
    assert lead.post(_url(bid.bid_id), first).status_code == 200
    assert suppliermail.transfer_method(bid) == "SAMPLE secure file share"
    second = {"form": "transfer", "method": "SAMPLE plan room", "reason": "SAMPLE: changed"}
    chooser = lead.post(f"/bids/{bid.bid_id}/supplier-messages/", second)  # no package needed
    assert chooser.status_code == 200 and "SAMPLE plan room" in chooser.content.decode()
    assert suppliermail.transfer_method(bid) == "SAMPLE plan room"
    assert BidTransferMethod.objects.filter(bid=bid).count() == 2  # the earlier row is kept

    row = BidTransferMethod.objects.filter(bid=bid).first()
    assert row is not None
    row.method = "SAMPLE changed"
    with pytest.raises(TransferChangeRefused):
        row.save()
    for statement in (
        "UPDATE bid_transfer_method SET method = 'x'",
        "DELETE FROM bid_transfer_method",
    ):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement)
    assert BidTransferMethod.objects.filter(bid=bid).count() == 2


def test_b79b2_document_list_names_the_method(team: Team) -> None:
    bid, _alpha, _bravo = _setup(team, "SAMPLE-B79B2-LIST")
    drawing = _stored(bid, "SAMPLE-M-101.pdf", team.estimator)
    cui = _stored(bid, "SAMPLE-M-201.pdf", team.estimator, "CUI")
    client = _client(team.estimator, team.estimator_secret)
    form = {
        "invitation": "INV-002", "kind": "Invitation", "to": "bids@bravo.example.test",
        "subject": "SAMPLE invitation", "body": "SAMPLE: please quote package 23 HVAC.",
        "action": "doclist", "attach": [str(drawing.file_id)],
        "list": [str(drawing.file_id), str(cui.file_id)],
    }  # fmt: skip
    shown = client.post(_url(bid.bid_id), form)
    text = html.unescape(shown.content.decode())
    assert shown.status_code == 200 and "Review it, then press Send" in text
    line = (
        "These documents are not attached and are available by a transfer method not yet "
        "recorded (Unknown): SAMPLE-M-201.pdf (revision 1)."
    )
    assert "SAMPLE: please quote package 23 HVAC.\n\n" + line in text
    textarea = text.split('id="inv-INV-002"')[1].split("<textarea")[1].split("</textarea>")[0]
    assert line in textarea and "SAMPLE-M-101.pdf (revision 1)" not in textarea  # attached
    assert BidMessage.objects.count() == 0 and mail.outbox == []  # nothing is sent

    suppliermail.record_transfer_method(bid, "SAMPLE plan room", by=team.lead, reason="SAMPLE")
    assert suppliermail.document_list(bid, (cui.file_id,)) == (
        "These documents are not attached and are available by SAMPLE plan room: "
        "SAMPLE-M-201.pdf (revision 1)."
    )
    none = client.post(_url(bid.bid_id), form | {"list": [str(drawing.file_id)]})
    assert none.status_code == 400 and "tick the current documents" in none.content.decode()


def test_b79b2_command_sends_due_and_cancels_declined(team: Team) -> None:
    bid, alpha, bravo = _setup(team, "SAMPLE-B79B2-CMD")
    _smtp_on()
    later = timezone.now() + timedelta(minutes=10)
    reminder = _draft(kind="Reminder", subject="SAMPLE reminder", body="SAMPLE: quotes due soon")
    due = suppliermail.schedule_reminder(bid, bravo, "bids@bravo.example.test", reminder, later,
                                         by=team.estimator)  # fmt: skip
    gone = suppliermail.schedule_reminder(bid, alpha, "bids@alpha.example.test", reminder, later,
                                          by=team.estimator)  # fmt: skip
    future = suppliermail.schedule_reminder(
        bid, bravo, "bids@bravo.example.test", reminder, later + timedelta(days=3),
        by=team.estimator,
    )  # fmt: skip
    out = StringIO()
    call_command("send_supplier_reminders", stdout=out)
    assert "0 reminder(s) sent, 0 cancelled" in out.getvalue() and "3 waiting" in out.getvalue()

    alpha.response, alpha.decline_reason = "Declined", "SAMPLE: no capacity"
    alpha.updated_by = team.estimator
    alpha.save()
    BidMessage.objects.filter(pk__in=[due.pk, gone.pk]).update(
        scheduled_at=timezone.now() - timedelta(minutes=1)
    )
    out = StringIO()
    call_command("send_supplier_reminders", stdout=out)
    assert "1 reminder(s) sent, 1 cancelled, 0 refused by the mail server, 1 waiting" in (
        out.getvalue()
    )
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["bids@bravo.example.test"]
    due.refresh_from_db()
    gone.refresh_from_db()
    future.refresh_from_db()
    assert due.sent_at is not None and gone.cancel_reason == "invitation marked Declined"
    assert future.sent_at is None and future.cancelled_at is None


def test_b79b2_record_pack_holds_the_messages(team: Team) -> None:
    bid, alpha, bravo = _setup(team, "SAMPLE-B79B2-PACK")
    drawing = _stored(bid, "SAMPLE-M-101.pdf", team.estimator)
    run, handle, _name = recordpack.run_pack(team.estimator, bid)
    with handle:
        archive = zipfile.ZipFile(io.BytesIO(handle.read()))
    assert "Sent messages (7.9c): none held" in archive.read("MANIFEST.csv").decode()
    assert recordpack.MESSAGES_NAME not in archive.namelist()

    _smtp_on()
    sent = suppliermail.send(bid, bravo, "bids@bravo.example.test",
                             _draft(attachments=(drawing.file_id,)), by=team.estimator)  # fmt: skip
    later = timezone.now() + timedelta(days=2)
    kept = suppliermail.schedule_reminder(
        bid, alpha, "bids@alpha.example.test",
        _draft(kind="Reminder", subject="SAMPLE reminder", body="SAMPLE: due soon"), later,
        by=team.estimator,
    )  # fmt: skip
    run, handle, _name = recordpack.run_pack(team.estimator, bid)
    with handle:
        archive = zipfile.ZipFile(io.BytesIO(handle.read()))
    manifest = archive.read("MANIFEST.csv").decode()
    assert f"Sent messages (7.9c): 2 held in {recordpack.MESSAGES_NAME}" in manifest
    data = archive.read(recordpack.MESSAGES_NAME)
    listed = [
        r for r in csv.reader(io.StringIO(manifest)) if r and r[0] == recordpack.MESSAGES_NAME
    ]
    assert len(listed) == 1 and listed[0][3] == hashlib.sha256(data).hexdigest()
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8"))))
    assert [int(r["Message ID"]) for r in rows] == [sent.message_id, kept.message_id]
    first, second = rows
    assert first["Supplier"] == "SAMPLE Bravo Supply" and first["Invitation ID"] == "INV-002"
    assert first["Body (exact text)"] == "SAMPLE: please quote package 23 HVAC by 2027-02-01."
    assert (
        f"{drawing.file_id} | SAMPLE-M-101.pdf | {drawing.sha256}"
        == (first["Attachments (Document ID | name | SHA-256)"])
    )
    assert first["Sent by"] == team.estimator.get_username() and first["Sent at"]
    assert first["Mail-server response"] == "sent" and first["Drafted by AI (EST-23)"] == "No"
    assert second["Kind"] == "Reminder" and second["Scheduled at"] and not second["Sent at"]
    assert second["Approved by"] == team.estimator.get_username() and run.format == "zip"
