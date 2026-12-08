"""B32a: SF 18 and SF 1449 fill from the bid record (design 7.10; form fill review).

The forms are the shipped register editions (FL-001 SF 18 Rev. 6/95, FL-012 SF 1449
Rev. 11/2021), seeded into a tmp files root. The schedule of supplies/services waits for the
service quote (7.11, B33), so it is checked here as blank and listed. All data is SAMPLE.
"""

from datetime import date

import pytest
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b31a_forms import _federal
from test_b31a_forms import team as team  # noqa: F401 (fixture)
from test_b31b_fill import _fields, _no_signature, _offer
from test_b31c_forms_page import _url

from app.core.licences import save_registration
from app.estimating.models import Bid
from app.forms.contracts import FieldKind, FilledValue, FormRefused
from app.forms.fill import NOT_HELD, Q1, R1, SCHEDULE, field_map, fill_form
from app.forms.fills import store_fill
from app.forms.models import FormFill
from app.forms.offer import _blank_form
from app.forms.quotefill import fill_sf18, fill_sf1449
from app.forms.register import seed_forms

pytestmark = pytest.mark.django_db
P2 = "topmostSubform[0].Page2[0]."


def _set(pdf: bytes) -> dict[str, str]:
    """Fields holding a value; the SF 18 check boxes are /Off in the blank file."""
    return {n: v for n, (_, v) in _fields(pdf).items() if v and v != "/Off"}


def _registered(bid: Bid, team: Team) -> None:
    save_registration(team.admin, bid.business_unit_id, date(2026, 1, 1), "SAMPLE Services LLC",
                      "", "", "", "", "SAMPLE")  # fmt: skip


def test_b32a_sf18_quoter_items_filled_schedule_listed(team: Team) -> None:
    seed_forms()
    bid = _federal(team, "SAMPLE-B32A-001")
    _registered(bid, team)
    _offer(bid, team)

    form = fill_sf18(bid, by=team.estimator)

    assert _set(form.pdf) == {
        Q1 + "NameOfQuoter[0]": "SAMPLE Services LLC",
        Q1 + "DateOfQuotation[0]": "12/15/2026",
        Q1 + "NameOfSigner[0]": "SAMPLE Official",
        Q1 + "Title[0]": "SAMPLE President",
    }
    assert (form.form_id, form.edition) == ("FL-001", "STANDARD FORM 18 (REV. 6/1995)")
    assert Q1 + "SignatureField1[0]" in form.never_filled  # item 14
    _no_signature(form)
    blanks = {b.pdf_field: b for b in form.blanks}
    assert blanks[Q1 + "UnitPrice1[0]"].bid_field == SCHEDULE  # item 11, the service quote
    assert blanks[Q1 + "SuppliesServices[17]"].bid_field == SCHEDULE
    assert blanks[Q1 + "StreetAddress3[0]"].bid_field == NOT_HELD  # 13b
    assert Q1 + "RequestNo[0]" not in blanks  # item 1: issued by the buyer
    assert Q1 + "IssuedBy[0]" not in blanks


def test_b32a_sf1449_offeror_items_filled_schedule_listed(team: Team) -> None:
    seed_forms()
    bid = _federal(team, "SAMPLE-B32A-002")
    _registered(bid, team)
    _offer(bid, team)

    form = fill_sf1449(bid, by=team.estimator)

    assert _set(form.pdf) == {
        R1 + "contractoraddress[0]": "SAMPLE Services LLC",
        R1 + "signername[0]": "SAMPLE Official",
        R1 + "signertitle[0]": "SAMPLE President",
    }
    assert (form.form_id, form.edition) == ("FL-012", "STANDARD FORM 1449 (REV. 11/2021)")
    assert {R1 + "SignatureField2[0]", R1 + "SignatureField2[1]"} <= set(form.never_filled)
    _no_signature(form)
    blanks = {b.pdf_field: b for b in form.blanks}
    for field in (R1 + "schedule1[0]", R1 + "unitprice8[0]", P2 + "schedule9[0]",
                  P2 + "amount36[0]", P2 + "ITEMNUM36[0]"):  # fmt: skip
        assert blanks[field].bid_field == SCHEDULE  # items 19-24 (block 20 continuation)
    assert blanks[R1 + "Date[1]"].label == "30c Date signed"
    assert R1 + "solicitationnumber[0]" not in blanks  # item 5: the Government's
    assert P2 + "authorizedname[0]" not in blanks  # item 32d


def test_b32a_unknown_entries_left_blank_and_refusals(team: Team) -> None:
    seed_forms()
    bid = _federal(team, "SAMPLE-B32A-003")
    for fill in (fill_sf18, fill_sf1449):
        form = fill(bid, by=team.estimator)  # no registration, offer data or official name
        assert not _set(form.pdf)
        assert all(b.reason for b in form.blanks)
        with pytest.raises(FormRefused, match="bid team"):
            fill(bid, by=team.outsider)
        with pytest.raises(FormRefused, match="Federal and Defense"):
            fill(_bid(team, f"SAMPLE-B32A-C{fill.__name__[-2:]}"), by=team.estimator)
    listed = {b.pdf_field for b in fill_sf18(bid, by=team.estimator).blanks}
    assert {Q1 + "NameOfQuoter[0]", Q1 + "DateOfQuotation[0]", Q1 + "Title[0]"} <= listed


def test_b32a_maps_refuse_other_editions_and_never_write_government_fields(team: Team) -> None:
    seed_forms()
    sf18 = _blank_form("FL-001")[1]
    sf1449 = _blank_form("FL-012")[1]
    with pytest.raises(FormRefused, match="does not have the fields of SF 18"):
        field_map("FL-001", "SF 18", "SAMPLE", sf1449)
    form = field_map("FL-012", "SF 1449", "SAMPLE", sf1449)
    kinds = {e.pdf_field: e.kind for e in form.fields}
    assert kinds[R1 + "SignatureField2[0]"] is FieldKind.SIGNATURE
    assert kinds[R1 + "TOTALAWARD[0]"] is FieldKind.GOVERNMENT
    given = {
        n: FilledValue(n, "SAMPLE", "SAMPLE") for n in (R1 + "TOTALAWARD[0]", R1 + "schedule1[0]")
    }
    out = fill_form(form, sf1449, given)
    assert out.filled == () and not _set(out.pdf)
    assert {e.kind for e in field_map("FL-001", "SF 18", "SAMPLE", sf18).fields} == {
        FieldKind.FILL,
        FieldKind.NOT_MAPPED,
        FieldKind.GOVERNMENT,
        FieldKind.SIGNATURE,
    }


def test_b32a_forms_page_stores_both_fills_with_blank_lists(team: Team) -> None:
    seed_forms()
    bid = _federal(team, "SAMPLE-B32A-004")
    _offer(bid, team)
    client = _client(team.estimator, team.estimator_secret)
    body = client.get(_url(bid)).content.decode()
    assert 'id="fill-FL-001"' in body and 'id="fill-FL-012"' in body
    for form_id in ("FL-001", "FL-012"):
        page = client.post(_url(bid), {"action": "fill", "form": form_id})
        assert page.status_code == 200, page.content.decode()
    fills = {f.form_id: f for f in FormFill.objects.filter(bid=bid)}
    assert fills["FL-001"].file.name == "SF 18 SAMPLE-B32A-004 filled.pdf"
    assert fills["FL-012"].file.name == "SF 1449 SAMPLE-B32A-004 filled.pdf"
    assert any(b["bid_field"] == SCHEDULE for b in fills["FL-012"].blanks)
    body = client.get(_url(bid)).content.decode()
    assert "Commercial products and services offer (SF 1449)" in body
    assert "Request for quotations (SF 18)" in body
    refill = store_fill(bid, "FL-001", by=team.estimator)
    assert refill.file.revision == 2
