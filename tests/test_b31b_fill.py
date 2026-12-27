"""B31b: SF 1442, SF 24 and SF 30 fill from the bid record (design 7.10, 11.3 AT-F1).

Done when: test_at_f1_sf1442_offer_fill ("Offeror fields match the approved bid; every SF 30
acknowledged; signature left blank"). AT-F2 is B73's; AT-F3 is later (the blank list is
checked here). Forms are the shipped register editions, seeded into a tmp files root.
All data is SAMPLE.
"""

from datetime import date
from decimal import Decimal
from io import BytesIO
from zoneinfo import ZoneInfo

import pytest
from pypdf import PdfReader
from test_b18a_steps import Team, _bid
from test_b30c_est_tasks import _approve_price
from test_b31a_forms import SF24, SF30, _federal, _sf30, _stored
from test_b31a_forms import team as team  # noqa: F401 (fixture)

from app.core.licences import save_registration
from app.estimating import steps
from app.estimating.models import Bid, ChangeTrigger
from app.forms.contracts import FieldKind, FilledForm, FilledValue, FormRefused
from app.forms.fill import NOT_HELD, P1, P2, S0, field_map, fill_form
from app.forms.models import AmendmentAck, OfferData
from app.forms.offer import fill_sf24, fill_sf30, fill_sf1442, set_offer_data
from app.forms.register import seed_forms
from app.forms.sf30 import acknowledge, import_sf30
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate

pytestmark = pytest.mark.django_db


def _fields(pdf: bytes) -> dict[str, tuple[str | None, str]]:
    """Qualified name -> (field type, value) of every terminal field."""
    fields = PdfReader(BytesIO(pdf)).get_fields() or {}
    return {n: (f.get("/FT"), str(f.get("/V") or "")) for n, f in fields.items() if f.get("/FT")}


def _no_signature(form: FilledForm) -> None:
    fields = _fields(form.pdf)
    signatures = [n for n, (ft, _) in fields.items() if ft == "/Sig"]
    assert signatures and all(fields[n][1] == "" for n in signatures)
    assert set(signatures) <= set(form.never_filled)
    listed = {b.pdf_field for b in form.blanks}
    assert not listed & set(form.never_filled)  # never-filled fields are not warnings


def _offer(bid: Bid, team: Team) -> None:
    team.official.first_name, team.official.last_name = "SAMPLE", "Official"
    team.official.save()
    set_offer_data(bid, Tracked(Decimal(60), Marker.NONE),
                   TrackedDate(date(2026, 12, 15), Marker.NONE), "SAMPLE President",
                   by=team.estimator)  # fmt: skip


def test_at_f1_sf1442_offer_fill(team: Team) -> None:
    seed_forms()
    bid = _federal(team, "SAMPLE-B31B-001")
    sf30 = _stored(bid, "SAMPLE-SF30-0001.pdf", _sf30("SAMPLE-0001", "11/30/2026"), team.estimator)
    import_sf30(bid, str(sf30.file_id), by=team.estimator)
    hand = steps.record_change(bid.bid_id, ChangeTrigger.ADDENDUM.value,
                               by=str(team.estimator.pk), detail="SAMPLE addendum 2")  # fmt: skip
    _offer(bid, team)
    with pytest.raises(FormRefused, match="every addendum must be acknowledged"):
        fill_sf1442(bid, by=team.estimator)
    acknowledge(hand, "SAMPLE-0002", None, by=team.estimator)  # date Unknown
    with pytest.raises(FormRefused, match="price is not approved"):
        fill_sf1442(bid, by=team.estimator)
    _approve_price(bid, team)

    form = fill_sf1442(bid, by=team.estimator)

    fields = _fields(form.pdf)
    assert {n: v for n, (_, v) in fields.items() if v} == {
        P2 + "CalendarDays2[0]": "60",
        P2 + "AmendmentNo1[0]": "SAMPLE-0001",
        P2 + "AmendmentDate1[0]": "11/30/2026",
        P2 + "AmendmentNo2[0]": "SAMPLE-0002",
        P2 + "NameandTitle[0]": "SAMPLE Official, SAMPLE President",
        P2 + "OfferDate[0]": "12/15/2026",
    }
    assert (form.form_id, form.edition) == ("FL-010", "STANDARD FORM 1442 (REV. 12/2022)")
    assert P2 + "SignatureField3[0]" in form.never_filled  # 20b
    _no_signature(form)
    blanks = {b.pdf_field: b for b in form.blanks}
    assert blanks[P2 + "AmendmentDate2[0]"].bid_field == "Amendment acknowledgment 2: date"
    assert blanks[P2 + "TelephoneNo\\.[0]"].bid_field == NOT_HELD
    assert "Legal name" in blanks[P2 + "NameofOfferor[0]"].bid_field  # none recorded here
    assert P2 + "AmendmentNo3[0]" in blanks
    assert P2 + "ItemsAccepted[0]" not in blanks  # 21: "To be completed by the Government"
    assert "topmostSubform[0].Page1[0].SolicitationNo[0]" not in blanks
    assert {f.source for f in form.filled} >= {"offer data: acceptance period",
                                               "amendment acknowledgment SAMPLE-0001"}  # fmt: skip


def test_b31b_sf1442_refusals(team: Team) -> None:
    seed_forms()
    commercial = _bid(team, "SAMPLE-B31B-002")
    with pytest.raises(FormRefused, match="Federal and Defense"):
        fill_sf1442(commercial, by=team.estimator)
    bid = _federal(team, "SAMPLE-B31B-003")
    with pytest.raises(FormRefused, match="bid team"):
        fill_sf1442(bid, by=team.outsider)
    for n in range(11):
        change = steps.record_change(bid.bid_id, ChangeTrigger.ADDENDUM.value,
                                     by=str(team.estimator.pk), detail=f"SAMPLE {n}")  # fmt: skip
        acknowledge(change, f"SAMPLE-{n:02}", None, by=team.estimator)
    _approve_price(bid, team)
    with pytest.raises(FormRefused, match="more than 10 amendments"):
        fill_sf1442(bid, by=team.estimator)
    with pytest.raises(FormRefused, match="does not have the fields of SF 1442"):
        field_map("FL-010", "SF 1442", "SAMPLE", SF24.read_bytes())


def test_b31b_sf1442_unknown_offer_data_is_left_blank_and_listed(team: Team) -> None:
    seed_forms()
    bid = _federal(team, "SAMPLE-B31B-004")
    _approve_price(bid, team)
    form = fill_sf1442(bid, by=team.estimator)  # no offer data, no amendments
    assert not any(v for _, v in _fields(form.pdf).values())
    listed = {b.pdf_field for b in form.blanks}
    assert {P2 + "CalendarDays2[0]", P2 + "OfferDate[0]", P2 + "NameandTitle[0]"} <= listed


def test_b31b_sf24_principal_and_bid_data(team: Team) -> None:
    seed_forms()
    bid = _federal(team, "SAMPLE-B31B-005")
    save_registration(team.admin, bid.business_unit_id, date(2026, 1, 1), "SAMPLE Mechanical LLC",
                      "", "", "", "", "SAMPLE")  # fmt: skip
    form = fill_sf24(bid, by=team.estimator)
    due = bid.due_utc.astimezone(ZoneInfo(bid.due_tz)).date()
    fields = _fields(form.pdf)
    assert {n: v for n, (_, v) in fields.items() if v} == {
        S0 + "princple[0]": "SAMPLE Mechanical LLC",
        S0 + "BIDDATE[0]": due.strftime("%m/%d/%Y"),
        S0 + "FORCONSTRUCTION[0]": "Construction",
    }
    _no_signature(form)
    assert S0 + "DATEBONDEX[0]" in form.never_filled  # bond execution
    assert "form1[0].#subform[1].name_title1[0]" in form.never_filled
    listed = {b.pdf_field for b in form.blanks}
    assert {S0 + "STATE[0]", S0 + "PERCENTBID[0]", S0 + "INVITATIONNO[0]", S0 + "surety[0]",
            "form1[0].#subform[2].exceedollas[0]"} <= listed  # fmt: skip
    with pytest.raises(FormRefused, match="Federal and Defense"):
        fill_sf24(_bid(team, "SAMPLE-B31B-006"), by=team.estimator)


def test_b31b_sf30_15a_fill_keeps_the_government_items(team: Team) -> None:
    seed_forms()
    bid = _federal(team, "SAMPLE-B31B-007")
    sf30 = _stored(bid, "SAMPLE-SF30-0007.pdf", _sf30("SAMPLE-0007", "12/01/2026"), team.estimator)
    change = import_sf30(bid, str(sf30.file_id), by=team.estimator)
    _offer(bid, team)
    form = fill_sf30(AmendmentAck.objects.get(change=change), by=team.estimator)
    fields = _fields(form.pdf)
    assert fields[P1 + "NameandTitleSigner[0]"][1] == "SAMPLE Official, SAMPLE President"
    assert fields[P1 + "AmendmentNo[0]"][1] == "SAMPLE-0007"  # the Government's item 2 kept
    assert fields[P1 + "SignatureField1[1]"][1] == ""  # 15B
    _no_signature(form)
    assert [b.pdf_field for b in form.blanks] == [P1 + "DateSigned[0]"]  # 15C
    hand = steps.record_change(bid.bid_id, ChangeTrigger.ADDENDUM.value,
                               by=str(team.estimator.pk), detail="SAMPLE addendum")  # fmt: skip
    acknowledge(hand, "SAMPLE-0008", None, by=team.estimator)
    with pytest.raises(FormRefused, match="acknowledged by hand"):
        fill_sf30(AmendmentAck.objects.get(change=hand), by=team.estimator)


def test_b31b_filler_never_writes_signature_bond_or_government_fields() -> None:
    pdf = SF24.read_bytes()
    form = field_map("FL-002", "SF 24", "SAMPLE", pdf)
    kinds = {e.pdf_field: e.kind for e in form.fields}
    sig = "form1[0].#subform[1].SignatureField1[0]"
    assert kinds[sig] is FieldKind.SIGNATURE
    assert kinds[S0 + "DATEBONDEX[0]"] is FieldKind.BOND_EXECUTION
    given = {name: FilledValue(name, "SAMPLE", "SAMPLE test")
             for name in (sig, S0 + "DATEBONDEX[0]", S0 + "princple[0]")}  # fmt: skip
    filled = fill_form(form, pdf, given)
    values = _fields(filled.pdf)
    assert (values[S0 + "princple[0]"][1], values[S0 + "DATEBONDEX[0]"][1]) == ("SAMPLE", "")
    assert values[sig][1] == ""
    assert [f.pdf_field for f in filled.filled] == [S0 + "princple[0]"]
    sf30 = field_map("FL-008", "SF 30", "SAMPLE", SF30.read_bytes())
    gov = P1 + "AmendmentNo[0]"
    assert {e.pdf_field: e.kind for e in sf30.fields}[gov] is FieldKind.GOVERNMENT
    out = fill_form(sf30, SF30.read_bytes(), {gov: FilledValue(gov, "SAMPLE", "SAMPLE")})
    assert _fields(out.pdf)[gov][1] == "" and out.filled == ()
    with pytest.raises(FormRefused, match="does not have the fields"):
        fill_form(form, SF30.read_bytes(), {})


def test_b31b_offer_data_entries(team: Team) -> None:
    bid = _federal(team, "SAMPLE-B31B-008")
    unknown = TrackedDate.unknown("SAMPLE not entered")
    with pytest.raises(FormRefused, match="bid team"):
        set_offer_data(bid, Tracked(Decimal(60), Marker.NONE), unknown, "", by=team.outsider)
    with pytest.raises(FormRefused, match="whole number"):
        set_offer_data(bid, Tracked(Decimal("60.5"), Marker.NONE), unknown, "", by=team.estimator)
    with pytest.raises(FormRefused, match="value or Unknown"):
        set_offer_data(bid, Tracked.not_applicable("SAMPLE"), unknown, "", by=team.estimator)
    set_offer_data(bid, Tracked.unknown("SAMPLE"), unknown, " SAMPLE CEO ", by=team.estimator)
    set_offer_data(bid, Tracked(Decimal(90), Marker.NONE), unknown, "SAMPLE CEO", by=team.estimator)
    row = OfferData.objects.get(bid=bid)
    days: Tracked = getattr(row, "acceptance_days")  # noqa: B009
    assert (days.value, row.signer_title, OfferData.objects.count()) == (
        Decimal(90),
        "SAMPLE CEO",
        1,
    )
