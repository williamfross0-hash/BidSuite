"""SF 30 import and amendment acknowledgments (design 7.10, 7.3; block B31a).

7.10 SF 30 "Native import: each SF 30 creates an addendum record that reopens affected
steps (A3) and an acknowledgment row on the bid form". import_sf30() reads the uploaded SF
30 (a current file of the bid), records a 7.3 "Addendum" change event through
steps.record_change (the bid team member confirms the steps it reopens, as on the Record a
change page) and writes its AmendmentAck row. acknowledge() writes the row for an addendum
recorded by hand. unacknowledged() lists the addenda still without one (AT-F1, T12 check 1).

TODO(design): 7.10 does not say which SF 30 items give the acknowledgment's number and
date: item 2 (Amendment/Modification number) and item 3 (Effective date) are used; a blank
or unreadable date is Unknown. Item 9A (solicitation number) is read but not compared:
no bid field holds the solicitation number.
TODO(design): 7.10 "re-checks the edition printed on each solicitation's form": an SF 30
whose fields are not those of the register edition (Rev. 11/2016) is refused, not flagged.
"""

import hashlib
from datetime import date, datetime
from io import BytesIO

from django.db import transaction
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.files import files_root
from app.core.models import BidFile, User
from app.estimating import addendumdocs
from app.estimating.contracts import BidType
from app.estimating.models import Bid, BidTeamMember, ChangeEvent, ChangeTrigger
from app.estimating.steps import StepRefused, record_change
from app.forms.contracts import FormRefused, Sf30Fields
from app.forms.models import AmendmentAck
from app.rules.contracts import Marker
from app.rules.tracked import TrackedDate

PAGE1 = "topmostSubform[0].Page1[0]."
F_AMENDMENT = PAGE1 + "AmendmentNo[0]"  # item 2
F_EFFECTIVE = PAGE1 + "EffectiveDate[0]"  # item 3
F_SOLICITATION = PAGE1 + "AmendmentNo[1]"  # item 9A
DATE_FORMATS = ("%m/%d/%Y", "%m%d%Y", "%m-%d-%Y", "%Y-%m-%d")
SF30_BID_TYPES = (BidType.FEDERAL.value, BidType.DEFENSE.value)  # 7.10 "Used by"


def _date(text: str) -> date | None:
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()  # noqa: DTZ007 (a calendar date)
        except ValueError:
            continue
    return None


def read_sf30(pdf: bytes) -> Sf30Fields:
    """Item 2, item 3 and item 9A of an SF 30 of the register edition."""
    try:
        fields = PdfReader(BytesIO(pdf)).get_fields() or {}
    except (PdfReadError, ValueError, OSError) as error:
        raise FormRefused(f"not a readable PDF: {error}") from None
    if not all(name in fields for name in (F_AMENDMENT, F_EFFECTIVE, F_SOLICITATION)):
        raise FormRefused("the file is not an SF 30 with the fields of Rev. 11/2016")

    def text(name: str) -> str:
        value = fields[name].get("/V")
        return "" if value is None else str(value).strip()

    return Sf30Fields(text(F_AMENDMENT), _date(text(F_EFFECTIVE)), text(F_SOLICITATION))


def _bytes(row: BidFile) -> bytes:
    data = (files_root() / row.bid_ref / row.sha256).read_bytes()
    if hashlib.sha256(data).hexdigest() != row.sha256:
        raise FormRefused("the stored file does not match its hash")
    return data


def _on_team(bid: Bid, user: User) -> bool:
    return BidTeamMember.objects.filter(bid=bid, user=user).exists()


def _tracked(on: date | None, source: str) -> TrackedDate:
    if on is None:
        return TrackedDate.unknown("no amendment date given")
    return TrackedDate(on, Marker.NONE, source_ref=source)


def _ack(change: ChangeEvent, number: str, on: TrackedDate, file_id: str, by: User) -> None:
    if AmendmentAck.objects.filter(bid=change.bid, amendment_no=number).exists():
        raise FormRefused(f"amendment {number} is already acknowledged on this bid")
    row = AmendmentAck(
        change=change, bid=change.bid, amendment_no=number, sf30_file_id=file_id, created_by=by
    )
    setattr(row, "amendment_date", on)  # noqa: B010
    row.save()


def import_sf30(bid: Bid, file_id: str, *, by: User) -> ChangeEvent:
    """One SF 30 = one Addendum change event (7.3 reopen) + its acknowledgment row."""
    if bid.bid_type not in SF30_BID_TYPES:
        raise FormRefused("an SF 30 is imported on Federal and Defense bids (7.10)")
    if not _on_team(bid, by):
        raise FormRefused("only the bid team imports an SF 30")
    row = BidFile.objects.filter(
        bid_ref=str(bid.bid_id), file_id=int(file_id) if str(file_id).isdecimal() else -1,
        superseded=False,
    ).first()  # fmt: skip
    if row is None:
        raise FormRefused("the SF 30 must be a current file of this bid")
    fields = read_sf30(_bytes(row))
    if not fields.amendment_no:
        raise FormRefused("the SF 30 has no amendment number (item 2)")
    if AmendmentAck.objects.filter(bid=bid, amendment_no=fields.amendment_no).exists():
        raise FormRefused(f"amendment {fields.amendment_no} is already acknowledged on this bid")
    source = f"SF 30 item 3, file {row.file_id}"
    detail = f"SF 30 amendment {fields.amendment_no} imported from file {row.file_id} ({row.name})"
    with transaction.atomic():
        try:
            change = record_change(bid.bid_id, ChangeTrigger.ADDENDUM.value, by=str(by.pk),
                                   detail=detail)  # fmt: skip
        except StepRefused as error:
            raise FormRefused(str(error)) from None
        _ack(change, fields.amendment_no, _tracked(fields.effective_date, source),
             str(row.file_id), by)  # fmt: skip
        docs = [d.doc_id for d in addendumdocs.unrecorded(bid) if d.attachment_id == row.file_id]
        addendumdocs.link(change, docs, by=by)  # BS-036
    return change


def acknowledge(
    change: ChangeEvent, amendment_no: str, amendment_date: date | None, *, by: User
) -> None:
    """The acknowledgment row of an addendum recorded without an SF 30 import."""
    if change.trigger != ChangeTrigger.ADDENDUM.value:
        raise FormRefused("only an addendum change is acknowledged")
    if not _on_team(change.bid, by):
        raise FormRefused("only the bid team acknowledges an addendum")
    if AmendmentAck.objects.filter(change=change).exists():
        raise FormRefused("this addendum is already acknowledged")
    number = amendment_no.strip()
    if not number:
        raise FormRefused("give the amendment number")
    source = f"entered by person {by.pk}"
    with transaction.atomic():
        _ack(change, number, _tracked(amendment_date, source), "", by)


def unacknowledged(bid: Bid) -> list[ChangeEvent]:
    """The bid's addendum changes with no acknowledgment row, oldest first."""
    return list(
        ChangeEvent.objects.filter(
            bid=bid, trigger=ChangeTrigger.ADDENDUM.value, ack__isnull=True
        ).order_by("created_at", "change_id")
    )
