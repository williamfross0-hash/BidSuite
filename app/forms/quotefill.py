"""The SF 18 and SF 1449 fills from the bid record (design 7.10; block B32a).

7.10: SF 18 "Native fill"; SF 1449 "Native fill of schedule of supplies/services (block 20
continuation) from the service quote". Service quotes (7.11) are block B33, not built yet, so
these fills take only what the bid record already holds, from the same sources B31b uses:

- SF 18: 13a name of quoter (JV legal name or the unit's registration legal name), 15 date of
  quotation (offer data: offer date), 16a signer (the bid's Authorized Official), 16c title
  (offer data: signer title);
- SF 1449: 17a contractor/offeror name, 30b name and title of signer.

Every other offeror field (the schedule, addresses, telephone, codes, discounts, the SF 1449
30c date signed) is left blank and listed; signatures (SF 18 item 14, SF 1449 30a) are never
filled. Each fill returns the FilledForm; B31c's store_fill stores it with its blank list.

TODO(design): 7.10 SF 1449 schedule "from the service quote" (and the SF 18 item 11
schedule): block B33 fills them from the 7.11 service quote; until then they are listed as
blank with the bid field "Service quote lines (7.11, block B33)".
TODO(design): 7.10 names no SF 18 / SF 1449 item list or bid type; the fills are offered on
Federal and Defense bids (as SF 1442) with no price-approval check, because no price is
filled yet. When B33 fills prices, it should require the quote's price approval.
"""

from datetime import date

from app.core.contracts import Designation
from app.core.models import User
from app.estimating.models import Bid, BidTeamMember
from app.forms.contracts import FilledForm, FilledValue, FormRefused
from app.forms.fill import Q1, R1, SF18, SF1449, field_map, fill_form
from app.forms.models import OfferData
from app.forms.offer import (
    _blank_form,
    _contact,
    _mmddyyyy,
    _name_and_address,
    _principal,
    _put,
    _team,
)
from app.forms.sf30 import SF30_BID_TYPES
from app.rules.contracts import Marker
from app.rules.tracked import TrackedDate


def _federal(bid: Bid) -> None:
    if bid.bid_type not in SF30_BID_TYPES:
        raise FormRefused("SF 18 and SF 1449 are filled on Federal and Defense bids (7.10)")


SF18_ADDRESS = {"StreetAddress3[0]": "street", "City3[0]": "city", "State3[0]": "state",
                "ZipCode3[0]": "zip_code"}  # fmt: skip


def _official(bid: Bid) -> FilledValue | None:
    row = BidTeamMember.objects.filter(
        bid=bid, designation=Designation.AUTHORIZED_OFFICIAL.value
    ).first()
    name = row.user.get_full_name().strip() if row is not None else ""
    return FilledValue("", name, "Authorized Official") if name else None


def _title(offer: OfferData | None) -> FilledValue | None:
    title = offer.signer_title if offer is not None else ""
    return FilledValue("", title, "offer data: signer title") if title else None


def _offer_date(offer: OfferData | None) -> FilledValue | None:
    if offer is None:
        return None
    on: TrackedDate = getattr(offer, "offer_date")  # noqa: B009
    if on.marker is Marker.NONE and isinstance(on.value, date):
        return FilledValue("", _mmddyyyy(on.value), "offer data: offer date")
    return None


def _fill(form_id: str, values: dict[str, FilledValue]) -> FilledForm:
    record, pdf = _blank_form(form_id)
    return fill_form(field_map(record.form_id, record.form_no, record.edition, pdf), pdf, values)


def fill_sf18(bid: Bid, *, by: User) -> FilledForm:
    """SF 18 quoter items 13a, 15, 16a and 16c of a Federal/Defense bid."""
    _federal(bid)
    _team(bid, by)
    offer = OfferData.objects.filter(bid=bid).first()
    values: dict[str, FilledValue] = {}
    _put(values, Q1 + "NameOfQuoter[0]", _principal(bid))
    for field, part in SF18_ADDRESS.items():
        _put(values, Q1 + field, _contact(bid, part))
    _put(values, Q1 + "DateOfQuotation[0]", _offer_date(offer))
    _put(values, Q1 + "NameOfSigner[0]", _official(bid))
    _put(values, Q1 + "Title[0]", _title(offer))
    return _fill(SF18.form_id, values)


def fill_sf1449(bid: Bid, *, by: User) -> FilledForm:
    """SF 1449 offeror items 17a (name) and 30b (name and title of signer)."""
    _federal(bid)
    _team(bid, by)
    offer = OfferData.objects.filter(bid=bid).first()
    values: dict[str, FilledValue] = {}
    _put(values, R1 + "contractoraddress[0]", _name_and_address(bid))
    _put(values, R1 + "TextField1[1]", _contact(bid, "phone"))
    _put(values, R1 + "signername[0]", _official(bid))
    _put(values, R1 + "signertitle[0]", _title(offer))
    return _fill(SF1449.form_id, values)
