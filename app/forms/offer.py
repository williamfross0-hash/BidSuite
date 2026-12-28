"""Offer data and the SF 1442, SF 24 and SF 30 fills from the bid record (7.10; B31b).

7.10 SF 1442 "Native fill of the offeror section from the bid record: acceptance period,
amendment acknowledgments, name and title of signer (20a), offer date (20c); signature (20b)
left blank". SF 24 "Native fill of principal and bid data". SF 30: the offeror's 15A on an
imported SF 30. AT-F1 "Offeror fields match the approved bid; every SF 30 acknowledged;
signature left blank".

B31b plan (standing approval 2026-12-07): no bid field holds the acceptance period, the offer
date or the signer's title, so the bid team enters them in OfferData; the signer's name is
the bid's Authorized Official; item 19 is read from the AmendmentAck rows; "approved bid" is
an uncleared step 7 Price approval. B141 (owner decision 2026-12-27, BS-037) adds the values
the bid already holds: item 14 name, item 17 amounts, the bond percentage and limit, and the
invitation number of an imported SF 30. Each fill returns the FilledForm (bytes and blank list);
nothing is stored here.
"""

import hashlib
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction

from app.core.contracts import Designation
from app.core.files import files_root
from app.core.licences import registration_in_effect
from app.core.models import BidFile, LibraryVersion, User
from app.core.templatetags.ui import dollars
from app.estimating import addendumdocs, bidguarantee, reconcile, releaseterms
from app.estimating.contracts import BidRole
from app.estimating.models import ApprovalAction, Bid, BidTeamMember, JvDetail, StepApproval
from app.forms.contracts import FilledForm, FilledValue, FormRefused
from app.forms.fill import P1, P2, S0, SF24, SF30, SF1442, field_map, fill_form
from app.forms.models import AmendmentAck, FormRecord, OfferData
from app.forms.sf30 import SF30_BID_TYPES, _bytes, read_sf30, unacknowledged
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

AMOUNT_LINES = 8  # item 17 is one box: a longer bid form stays on the priced bid schedule
PRICE_STEP = 7  # 7.3b step 7 part 2: Price approval
SLOTS = 10  # SF 1442 item 19 has ten amendment slots
F_15A = P1 + "NameandTitleSigner[0]"


def _mmddyyyy(on: date) -> str:
    return on.strftime("%m/%d/%Y")  # the forms: "2 digit month, 2 digit day and 4 digit year"


def _team(bid: Bid, by: User) -> None:
    if not BidTeamMember.objects.filter(bid=bid, user=by).exists():
        raise FormRefused("only the bid team fills or enters offer data")


def _federal(bid: Bid) -> None:
    if bid.bid_type not in SF30_BID_TYPES:
        raise FormRefused("SF 1442, SF 24 and SF 30 are filled on Federal and Defense bids (7.10)")


def set_offer_data(
    bid: Bid, acceptance_days: Tracked, offer_date: TrackedDate, signer_title: str, *, by: User
) -> OfferData:
    """The bid team enters item 17 days, item 20c date and the 20a title (Unknown allowed)."""
    _team(bid, by)
    for marker in (acceptance_days.marker, offer_date.marker):
        if marker not in (Marker.NONE, Marker.UNKNOWN):
            raise FormRefused("an offer entry is a value or Unknown")
    days = acceptance_days.value
    if days is not None and (days < 0 or days != days.to_integral_value()):
        raise FormRefused("the acceptance period is a whole number of calendar days")
    if offer_date.value is not None and type(offer_date.value) is not date:
        raise FormRefused("the offer date is a calendar date")
    with transaction.atomic():
        row = OfferData.objects.select_for_update().filter(bid=bid).first()
        row = row or OfferData(bid=bid)
        setattr(row, "acceptance_days", acceptance_days)  # noqa: B010
        setattr(row, "offer_date", offer_date)  # noqa: B010
        row.signer_title = signer_title.strip()
        row.updated_by = by
        row.save()
    return row


def _blank_form(form_id: str) -> tuple[FormRecord, bytes]:
    """The register edition's file from the Master Library, its hash checked."""
    record = FormRecord.objects.filter(form_id=form_id).first()
    if record is None or record.library_entry_id is None:
        raise FormRefused(f"{form_id} is not in the form library (run manage.py seed_forms)")
    version = LibraryVersion.objects.filter(entry_id=record.library_entry_id)
    latest = version.order_by("-version").first()
    if latest is None:
        raise FormRefused(f"{form_id} has no file in the Master Library")
    data = (files_root() / latest.path).read_bytes()
    if hashlib.sha256(data).hexdigest() != record.sha256:
        raise FormRefused(f"{form_id}: the library file does not match the register hash")
    return record, data


def _signer(bid: Bid, offer: OfferData | None) -> FilledValue | None:
    """20a / 15A: the bid's Authorized Official's name and the entered title."""
    official = BidTeamMember.objects.filter(
        bid=bid, designation=Designation.AUTHORIZED_OFFICIAL.value
    ).first()
    name = official.user.get_full_name().strip() if official is not None else ""
    title = offer.signer_title if offer is not None else ""
    if not (name and title):
        return None
    return FilledValue("", f"{name}, {title}", "Authorized Official + offer data")


def _put(values: dict[str, FilledValue], field: str, value: FilledValue | None) -> None:
    if value is not None:
        values[field] = FilledValue(field, value.value, value.source)


def fill_sf1442(bid: Bid, *, by: User) -> FilledForm:
    """SF 1442 offeror section (items 17, 19, 20a, 20c) of an approved Federal/Defense bid."""
    _federal(bid)
    _team(bid, by)
    if unacknowledged(bid):
        raise FormRefused("every addendum must be acknowledged before the SF 1442 is filled")
    waiting = addendumdocs.problems(bid)  # BS-036
    if waiting:
        raise FormRefused(f"{'; '.join(waiting)}. Record it on Record a change first.")
    approved = StepApproval.objects.filter(
        bid=bid, step_id=PRICE_STEP, action=ApprovalAction.PRICE_APPROVAL, cleared_at__isnull=True
    )
    if not approved.exists():
        raise FormRefused("the bid's price is not approved (step 7 Price approval)")
    acks = list(AmendmentAck.objects.filter(bid=bid).order_by("change__created_at", "pk"))
    if len(acks) > SLOTS:
        # TODO(design): 7.10 item 19 continuation beyond ten amendments is Unknown.
        raise FormRefused("more than 10 amendments: the item 19 continuation is Unknown")
    offer = OfferData.objects.filter(bid=bid).first()
    values: dict[str, FilledValue] = {}
    for n, ack in enumerate(acks, start=1):
        source = f"amendment acknowledgment {ack.amendment_no}"
        _put(values, P2 + f"AmendmentNo{n}[0]", FilledValue("", ack.amendment_no, source))
        on: TrackedDate = getattr(ack, "amendment_date")  # noqa: B009
        if on.marker is Marker.NONE and isinstance(on.value, date):
            _put(values, P2 + f"AmendmentDate{n}[0]",
                 FilledValue("", _mmddyyyy(on.value), source))  # fmt: skip
    if offer is not None:
        days: Tracked = getattr(offer, "acceptance_days")  # noqa: B009
        offered: TrackedDate = getattr(offer, "offer_date")  # noqa: B009
        if days.marker is Marker.NONE and days.value is not None:
            accept = FilledValue("", str(int(days.value)), "offer data: acceptance period")
            _put(values, P2 + "CalendarDays2[0]", accept)
        if offered.marker is Marker.NONE and isinstance(offered.value, date):
            _put(values, P2 + "OfferDate[0]",
                 FilledValue("", _mmddyyyy(offered.value), "offer data: offer date"))  # fmt: skip
    _put(values, P2 + "NameandTitle[0]", _signer(bid, offer))
    _put(values, P2 + "NameofOfferor[0]", _name_and_address(bid))
    _put(values, P2 + "TelephoneNo\\.[0]", _contact(bid, "phone"))
    _put(values, P2 + "Amounts[0]", _amounts(bid))
    record, pdf = _blank_form(SF1442.form_id)
    return fill_form(field_map(record.form_id, record.form_no, record.edition, pdf), pdf, values)


def _amounts(bid: Bid) -> FilledValue | None:
    """Item 17: every bid line of T10 with its price to the cent. Blank when one is not a
    confirmed amount, or when there are more lines than the box holds (B141, BS-037)."""
    rows = reconcile.lines(bid)
    prices = [reconcile.tracked(r, "extended") for r in rows]
    if not rows or len(rows) > AMOUNT_LINES or not all(p.usable for p in prices):
        return None
    text = "; ".join(
        f"{r.bid_line}: {dollars(p.to_cents().value or Decimal(0))}"
        for r, p in zip(rows, prices, strict=True)
    )
    return FilledValue("", text, "bid form (T10), approved price")


def _solicitation_no(bid: Bid) -> FilledValue | None:
    """The number on the bid's imported SF 30s (item 9A) when they all give the same one: no
    other bid field holds it (BS-037)."""
    ids = AmendmentAck.objects.filter(bid=bid).exclude(sf30_file_id="")
    numbers = set()
    for file_id in ids.values_list("sf30_file_id", flat=True):
        row = BidFile.objects.filter(bid_ref=str(bid.bid_id), file_id=int(file_id)).first()
        if row is not None:
            numbers.add(read_sf30(_bytes(row)).solicitation_no)
    numbers.discard("")
    if len(numbers) != 1:
        return None
    return FilledValue("", numbers.pop(), "imported SF 30, item 9A")


def _penal_sum(bid: Bid, values: dict[str, FilledValue]) -> None:
    """The percentage and the "not to exceed" amount, as the release inputs give them. An
    unconfirmed value is left blank."""
    terms = releaseterms.terms(bid)
    if terms is None or terms.security_required != "Yes":
        return
    percent = reconcile.tracked(terms, "penal_pct")
    limit, source = reconcile.tracked(terms, "penal_sum"), "release inputs: penal sum"
    if percent.usable and percent.value:
        shown = f"{(percent.value * 100).normalize():f}"
        _put(values, S0 + "PERCENTBID[0]", FilledValue("", shown, "release inputs: penal sum %"))
        if limit.value is None and terms.guarantee_rule == bidguarantee.CAPPED:
            limit = reconcile.tracked(terms, "guarantee_cap")
            source = "release inputs: cap of the bid guarantee"
    if not limit.usable or not limit.value:
        return
    whole, _, cents = f"{limit.to_cents().value:.2f}".partition(".")
    millions, rest = divmod(int(whole), 1_000_000)
    parts = {
        "MILLIONS": str(millions) if millions else "",
        "THOUSANDS": f"{rest // 1000:03d}" if millions else str(rest // 1000 or ""),
        "HUNDERDS": f"{rest % 1000:03d}",
        "CENTS": cents,
    }
    for name, text in parts.items():
        _put(values, S0 + f"{name}[0]", FilledValue("", text, source))


def _principal(bid: Bid) -> FilledValue | None:
    if bid.role == BidRole.JV.value:
        jv = JvDetail.objects.filter(bid=bid).first()
        name, source = (jv.jv_legal_name if jv else ""), "JV legal name (7.4 jv_detail)"
    else:
        found = registration_in_effect(bid.business_unit_id)
        name, source = (found.legal_name or ""), "business unit registration: legal name"
    return FilledValue("", name, source) if name.strip() else None


def _contact(bid: Bid, name: str) -> FilledValue | None:
    """One part of the unit's address or contact (B156, BS-085). A joint venture's own address
    is not held, so it stays blank."""
    if bid.role == BidRole.JV.value:
        return None
    text = registration_in_effect(bid.business_unit_id).contact(name)
    return FilledValue("", text, f"business unit registration: {name}") if text else None


def _address(bid: Bid) -> FilledValue | None:
    """The unit's business address on two lines, street and city given (B156)."""
    if bid.role == BidRole.JV.value:
        return None
    found = registration_in_effect(bid.business_unit_id)
    if not (found.contact("street") and found.contact("city")):
        return None
    lines = "\n".join(found.address_lines)
    return FilledValue("", lines, "business unit registration: address")


def _name_and_address(bid: Bid) -> FilledValue | None:
    """The legal name, with the address under it when it is held (B156)."""
    name, address = _principal(bid), _address(bid)
    if name is None or address is None:
        return name
    return FilledValue("", f"{name.value}\n{address.value}", f"{name.source}; address")


def fill_sf24(bid: Bid, *, by: User) -> FilledForm:
    """SF 24 principal and bid data (bid date, "For" Construction) of a Federal/Defense bid."""
    _federal(bid)
    _team(bid, by)
    due = bid.due_utc.astimezone(ZoneInfo(bid.due_tz)).date()
    values: dict[str, FilledValue] = {}
    _put(values, S0 + "princple[0]", _name_and_address(bid))
    _put(values, S0 + "BIDDATE[0]", FilledValue("", _mmddyyyy(due), "bid due date"))
    _put(values, S0 + "INVITATIONNO[0]", _solicitation_no(bid))
    _penal_sum(bid, values)
    # The bid record is the construction bid; service quotes are 7.11 (SF 1449/SF 18).
    _put(values, S0 + "FORCONSTRUCTION[0]",
         FilledValue("", "Construction", "bid record (construction bid)"))  # fmt: skip
    record, pdf = _blank_form(SF24.form_id)
    return fill_form(field_map(record.form_id, record.form_no, record.edition, pdf), pdf, values)


def fill_sf30(ack: AmendmentAck, *, by: User) -> FilledForm:
    """15A (name and title of signer) on the imported SF 30 of one acknowledgment."""
    bid = ack.bid
    _federal(bid)
    _team(bid, by)
    if not ack.sf30_file_id:
        raise FormRefused("this addendum was acknowledged by hand: there is no SF 30 file")
    row = BidFile.objects.filter(bid_ref=str(bid.bid_id), file_id=int(ack.sf30_file_id)).first()
    if row is None:
        raise FormRefused("the imported SF 30 file is not found")
    data = (files_root() / row.bid_ref / row.sha256).read_bytes()
    if hashlib.sha256(data).hexdigest() != row.sha256:
        raise FormRefused("the stored file does not match its hash")
    record = FormRecord.objects.filter(form_id=SF30.form_id).first()
    form_no, edition = (record.form_no, record.edition) if record else ("SF 30", "Unknown")
    values: dict[str, FilledValue] = {}
    _put(values, F_15A, _signer(bid, OfferData.objects.filter(bid=bid).first()))
    return fill_form(field_map(SF30.form_id, form_no, edition, data), data, values)
