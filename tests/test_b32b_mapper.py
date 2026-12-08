"""B32b: the Administrator form mapper (design 4C, 7.10).

4C: "upload a customer's fillable PDF, map its fields to bid data once, and publish it to the
form library". The customer form here is a SAMPLE fillable PDF built in the test; the
scanner is B13a's SAMPLE clamd. All data is SAMPLE.
"""

from io import BytesIO
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, TextStringObject
from test_b13a_upload import EICAR, FakeClamd
from test_b13a_upload import clamd as clamd  # noqa: F401 (fixture)
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b31a_forms import team as team  # noqa: F401 (fixture)
from test_b31b_fill import _offer
from test_b31c_forms_page import _url
from test_b32a_quote_fill import _registered

from app.core.files import files_root
from app.core.models import LibraryFolder
from app.forms.contracts import FieldKind, FormRefused
from app.forms.mapper import UNMAPPED, fill_mapped, publish, set_mapping, upload_form
from app.forms.models import FormChangeRefused, FormFill, MappedForm

pytestmark = pytest.mark.django_db
MAPPER = "/administration/forms/mapper/"
FIELDS = [  # (name, type, tooltip) of the SAMPLE customer RFQ form
    ("RfqNo", "/Tx", "SAMPLE buyer's RFQ number"),
    ("SupplierName", "/Tx", "Supplier legal name"),
    ("QuoteDate", "/Tx", "Date of quote"),
    ("SignerName", "/Tx", "Name and title of signer"),
    ("BidRef", "/Tx", "Supplier quote reference"),
    ("CageCode", "/Tx", "Supplier CAGE code"),
    ("Certify", "/Btn", "Supplier certifies compliance"),
    ("SupplierSignature", "/Sig", ""),
]


def _d(**items: object) -> DictionaryObject:
    """A PDF dictionary from keyword names (a SAMPLE helper)."""
    return DictionaryObject({NameObject(f"/{k}"): v for k, v in items.items()})


def _sample_form(fields: list[tuple[str, str, str]] = FIELDS) -> bytes:
    """A SAMPLE customer RFQ form with AcroForm fields (no real customer's form)."""
    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    refs = ArrayObject()
    for n, (name, ftype, tip) in enumerate(fields):
        top = 720 - 30 * n
        rect = ArrayObject([FloatObject(x) for x in (50, top - 20, 300, top)])
        field = _d(FT=NameObject(ftype), T=TextStringObject(name), Type=NameObject("/Annot"),
                   Subtype=NameObject("/Widget"), Rect=rect)  # fmt: skip
        if tip:
            field[NameObject("/TU")] = TextStringObject(tip)
        refs.append(writer._add_object(field))
    page[NameObject("/Annots")] = refs
    helv = _d(Type=NameObject("/Font"), Subtype=NameObject("/Type1"),
              BaseFont=NameObject("/Helvetica"))  # fmt: skip
    writer._root_object[NameObject("/AcroForm")] = _d(
        Fields=ArrayObject(refs),
        DA=TextStringObject("/Helv 0 Tf 0 g"),
        DR=_d(Font=_d(Helv=writer._add_object(helv))),
    )
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def _values(pdf: bytes) -> dict[str, str]:
    fields = PdfReader(BytesIO(pdf)).get_fields() or {}
    return {n: str(f.get("/V")) for n, f in fields.items() if f.get("/V") not in (None, "")}


@pytest.fixture
def scan(settings: Any, clamd: FakeClamd) -> None:  # noqa: F811
    settings.BIDSUITE_SCAN_ADDRESS = f"127.0.0.1:{clamd.port}"


def _upload(client: Client, data: bytes, name: str = "SAMPLE-RFQ.pdf", **kw: str) -> Any:
    form = {"form_no": "SAMPLE-RFQ-1", "title": "SAMPLE customer RFQ", "edition": "SAMPLE 01/2026",
            "attest_unclassified": "yes", **kw, "file": SimpleUploadedFile(name, data)}  # fmt: skip
    return client.post(MAPPER, form)


MAPPING = {
    "SupplierName": "Legal name: JV record or the unit's registration",
    "QuoteDate": "Offer data: offer date",
    "SignerName": "Authorized Official + Offer data: signer title",
    "BidRef": "Bid number",
    "RfqNo": "",  # completed by the customer
    "CageCode": "",  # not mapped
}


def test_b32b_uploaded_fillable_pdf_maps_and_fills(team: Team, scan: None) -> None:
    """Done when: Uploaded fillable PDF maps and fills (4C form mapper)."""
    admin = _client(team.admin, team.admin_secret)
    page = _upload(admin, _sample_form())
    assert page.status_code == 302
    form = MappedForm.objects.get()
    assert page["Location"] == f"{MAPPER}{form.form_id}/"
    assert (form.form_id, form.edition_m) == ("MF-0001", "Not verified")
    assert form.library_version.entry.folder == LibraryFolder.FORM_TEMPLATES.value
    names = [row["pdf_field"] for row in form.fields]
    assert names == sorted(name for name, _, _ in FIELDS)
    sig = next(r for r in form.fields if r["pdf_field"] == "SupplierSignature")
    assert sig["kind"] == FieldKind.SIGNATURE.value

    post: dict[str, str] = {"action": "map"}
    for n, name in enumerate(names):
        source = MAPPING.get(name, "")
        kind = FieldKind.FILL if source else FieldKind.NOT_MAPPED
        if name == "RfqNo":
            kind = FieldKind.GOVERNMENT
        if name == "Certify":
            kind = FieldKind.CERTIFICATION
        if name == "SupplierSignature":
            kind = FieldKind.SIGNATURE
        post |= {f"kind_{n}": kind.value, f"source_{n}": source}
    url = f"{MAPPER}{form.form_id}/"
    assert admin.post(url, post).status_code == 200
    assert admin.post(url, {"action": "publish"}).status_code == 200
    form.refresh_from_db()
    assert form.published_by == team.admin

    bid = _bid(team, "SAMPLE-B32B-001")  # a Commercial bid: customer forms apply to any type
    _registered(bid, team)
    _offer(bid, team)
    estimator = _client(team.estimator, team.estimator_secret)
    shown = estimator.get(_url(bid)).content.decode()
    assert 'id="fill-MF-0001"' in shown
    filled = estimator.post(_url(bid), {"action": "fill", "form": "MF-0001"})
    assert filled.status_code == 200, filled.content.decode()

    row = FormFill.objects.get(bid=bid, form_id="MF-0001")
    assert row.file.name == "SAMPLE-RFQ-1 SAMPLE-B32B-001 filled.pdf"
    pdf = (files_root() / row.file.bid_ref / row.file.sha256).read_bytes()
    assert _values(pdf) == {
        "SupplierName": "SAMPLE Services LLC",
        "QuoteDate": "12/15/2026",
        "SignerName": "SAMPLE Official, SAMPLE President",
        "BidRef": "SAMPLE-B32B-001",
    }
    assert {b["pdf_field"]: b["bid_field"] for b in row.blanks} == {"CageCode": UNMAPPED}
    assert "Supplier CAGE code" in filled.content.decode()  # the blank list on the page


def test_b32b_signature_and_certification_never_filled(team: Team, scan: None) -> None:
    form = upload_form(team.admin, SimpleUploadedFile("SAMPLE-RFQ.pdf", _sample_form()),
                       "SAMPLE-RFQ-2", "SAMPLE RFQ", "", True)  # fmt: skip
    with pytest.raises(FormRefused, match="signature field"):
        set_mapping(form, team.admin, {"SupplierSignature": ("Fill", "Bid number")})
    with pytest.raises(FormRefused, match="only text fields"):
        set_mapping(form, team.admin, {"Certify": ("Fill", "Bid number")})
    with pytest.raises(FormRefused, match="choose the bid field"):
        set_mapping(form, team.admin, {"BidRef": ("Fill", "SAMPLE price")})
    set_mapping(form, team.admin, {"BidRef": ("Fill", "Bid number"),
                                   "Certify": ("Certification", "")})  # fmt: skip
    publish(form, team.admin)
    bid = _bid(team, "SAMPLE-B32B-002")
    made = fill_mapped(bid, form.form_id, by=team.estimator)
    assert _values(made.pdf) == {"BidRef": "SAMPLE-B32B-002"}
    assert set(made.never_filled) == {"SupplierSignature", "Certify"}
    assert not {"SupplierSignature", "Certify"} & {b.pdf_field for b in made.blanks}


def test_b32b_upload_refusals(team: Team, scan: None) -> None:
    admin = _client(team.admin, team.admin_secret)
    assert _upload(admin, b"SAMPLE not a PDF").status_code == 400
    no_fields = _upload(admin, _sample_form([]))
    assert no_fields.status_code == 400 and "no fillable fields" in no_fields.content.decode()
    assert _upload(admin, _sample_form(), form_no="").status_code == 400
    assert _upload(admin, _sample_form(), attest_unclassified="").status_code == 400
    infected = _upload(admin, _sample_form() + b"\n" + EICAR)
    assert infected.status_code == 400 and "malware" in infected.content.decode()
    assert not MappedForm.objects.exists()


def test_b32b_administrators_only(team: Team, scan: None) -> None:
    estimator = _client(team.estimator, team.estimator_secret)
    assert estimator.get(MAPPER).status_code == 403
    assert _upload(estimator, _sample_form()).status_code == 403
    assert Client().get(MAPPER).status_code == 302  # signed out: sign-in page
    with pytest.raises(FormRefused, match="only Administrators"):
        upload_form(team.estimator, SimpleUploadedFile("SAMPLE.pdf", _sample_form()),
                    "SAMPLE", "SAMPLE", "", True)  # fmt: skip
    admin = _client(team.admin, team.admin_secret)
    assert 'href="/administration/forms/mapper/"' in admin.get("/administration/").content.decode()


def test_b32b_published_form_is_kept_and_drafts_are_not_filled(team: Team, scan: None) -> None:
    form = upload_form(team.admin, SimpleUploadedFile("SAMPLE-RFQ.pdf", _sample_form()),
                       "SAMPLE-RFQ-3", "SAMPLE RFQ", "", True)  # fmt: skip
    bid = _bid(team, "SAMPLE-B32B-003")
    with pytest.raises(FormRefused, match="unpublished"):
        fill_mapped(bid, form.form_id, by=team.estimator)
    with pytest.raises(FormRefused, match="at least one field"):
        publish(form, team.admin)
    set_mapping(form, team.admin, {"BidRef": ("Fill", "Bid number")})
    publish(form, team.admin)
    with pytest.raises(FormRefused, match="never changed"):
        set_mapping(form, team.admin, {"BidRef": ("Not mapped", "")})
    form.title = "SAMPLE changed"
    with pytest.raises(FormChangeRefused):
        form.save()
    with pytest.raises(FormChangeRefused):
        form.delete()
    with pytest.raises(FormRefused, match="bid team"):
        fill_mapped(bid, form.form_id, by=team.admin)
    again = upload_form(team.admin, SimpleUploadedFile("SAMPLE-RFQ.pdf", _sample_form()),
                        "SAMPLE-RFQ-3", "SAMPLE RFQ", "", True)  # fmt: skip
    assert again.form_id == "MF-0002" and again.library_version.version == 2
