"""The Administrator form mapper (design 4C, 7.10; block B32b).

4C: "upload a customer's fillable PDF, map its fields to bid data once, and publish it to the
form library; this is how recurring aerospace RFQ and PO forms are added without a software
release." 7.10: "fillable PDFs are mapped field by field once".

- upload_form(): an Administrator uploads the PDF. It must be readable and have at least one
  fillable field, checked before anything is stored; then B14 publish_version stores it in
  the Master Library (attestation, malware scan, SHA-256). Every field starts Not mapped
  (/Sig fields: Signature).
- set_mapping() / publish(): the Administrator maps each field while the form is a draft, then
  publishes it; a published form is never edited (upload again to change it).
- fill_mapped(): the bid team fills a published form through B31b fill_form (fields only;
  NEVER_FILLED kinds never written; blanks listed). B31c store_fill stores it.

TODO(design): 4C/7.10 do not list the bid fields a mapped field may take: only the sources the
native fills already read, and (B153, BS-083) the project, customer, bid price and bid
guarantee, which state, owner and bond forms ask for. A price is given only once step 7 is
approved and every line is confirmed; until then the field is left blank and listed.
TODO(design): 4C does not say how an uploaded form is checked or stored: readable PDF with a
fillable field, then the Master Library publish into "Form templates"; only text fields may be
Fill. The edition is kept as typed and stays Not verified (7.10).
TODO(design): 4C does not say which bids may use a published form: every bid type, bid team
only (customer RFQ and PO forms are not limited to Federal bids).
"""

import hashlib
from collections.abc import Callable, Mapping
from io import BytesIO
from zoneinfo import ZoneInfo

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.utils import timezone
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.access import is_administrator
from app.core.files import files_root
from app.core.library import LibraryRefused, publish_version
from app.core.models import LibraryEntry, LibraryFolder, User
from app.core.templatetags.ui import dollars
from app.estimating import priceschedule, reconcile, releaseterms
from app.estimating.models import Bid
from app.forms import payfields
from app.forms.contracts import (
    FieldKind,
    FieldMapEntry,
    FilledForm,
    FilledValue,
    FormMap,
    FormRefused,
)
from app.forms.fill import fill_form
from app.forms.models import MappedForm, OfferData
from app.forms.offer import (
    _address,
    _contact,
    _mmddyyyy,
    _name_and_address,
    _principal,
    _signer,
    _team,
)
from app.forms.quotefill import _offer_date, _official, _title
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, total

PREFIX = "MF-"
FOLDER = LibraryFolder.FORM_TEMPLATES.value
UNMAPPED = "Not mapped by the Administrator (form mapper)"
KINDS = {  # what the mapper page offers for a field, with its plain label
    FieldKind.FILL: "Fill from a bid field",
    FieldKind.NOT_MAPPED: "Not mapped: leave blank and list it",
    FieldKind.GOVERNMENT: "Completed by the customer: leave blank",
    FieldKind.SIGNATURE: "Signature: always blank",
    FieldKind.CERTIFICATION: "Certification: always blank",
    FieldKind.BOND_EXECUTION: "Bond execution: always blank",
}


def _offer(bid: Bid) -> OfferData | None:
    return OfferData.objects.filter(bid=bid).first()


def _days(bid: Bid) -> FilledValue | None:
    offer = _offer(bid)
    days: Tracked | None = getattr(offer, "acceptance_days") if offer else None  # noqa: B009
    if days is None or days.marker is not Marker.NONE or days.value is None:
        return None
    return FilledValue("", str(int(days.value)), "offer data: acceptance period")


def _due(bid: Bid) -> FilledValue:
    due = bid.due_utc.astimezone(ZoneInfo(bid.due_tz)).date()
    return FilledValue("", _mmddyyyy(due), "bid due date")


def _text(value: str, source: str) -> FilledValue | None:
    return FilledValue("", value, f"bid record: {source}") if value.strip() else None


def _price(bid: Bid) -> FilledValue | None:
    """The total of the base lines to the cent, once the price is approved (B153)."""
    lines = reconcile.lines(bid)
    base = [reconcile.tracked(r, "extended") for r in lines if r.line_type == "Base"]
    if not base or priceschedule.drafts(bid, lines):
        return None
    price = total(p.to_cents() for p in base).as_tracked()
    if price.value is None or not price.usable:
        return None
    return FilledValue("", dollars(price.value), "bid form (T10): approved total, base lines")


def _guarantee(name: str) -> Callable[[Bid], FilledValue | None]:
    """The bid guarantee as the release inputs give it: penal_pct or penal_sum (B153)."""

    def read(bid: Bid) -> FilledValue | None:
        terms = releaseterms.terms(bid)
        if terms is None or terms.security_required != "Yes":
            return None
        held = reconcile.tracked(terms, name)
        if held.value is None or not held.usable:
            return None
        if name == "penal_pct":
            shown = f"{(held.value * 100).normalize():f}%"
        else:
            shown = dollars(held.to_cents().value or held.value)
        return FilledValue("", shown, "release inputs: bid guarantee")

    return read


def _pay(name: str) -> Callable[[Bid], FilledValue | None]:
    return lambda bid: payfields.values(bid).get(name)


# Bid field -> its value on a bid (None = Unknown: left blank and listed).
SOURCES: dict[str, Callable[[Bid], FilledValue | None]] = {
    "Bid number": lambda bid: FilledValue("", bid.bid_no, "bid record: bid number"),
    "Legal name: JV record or the unit's registration": _principal,
    "Authorized Official": _official,
    "Offer data: signer title": lambda bid: _title(_offer(bid)),
    "Authorized Official + Offer data: signer title": lambda bid: _signer(bid, _offer(bid)),
    "Offer data: offer date": lambda bid: _offer_date(_offer(bid)),
    "Offer data: acceptance period": _days,
    "Bid due date": _due,
    "Company address": _address,
    "Company name and address": _name_and_address,
    "Company street address": lambda bid: _contact(bid, "street"),
    "Company city": lambda bid: _contact(bid, "city"),
    "Company state": lambda bid: _contact(bid, "state"),
    "Company ZIP code": lambda bid: _contact(bid, "zip_code"),
    "Company telephone": lambda bid: _contact(bid, "phone"),
    "Company e-mail": lambda bid: _contact(bid, "email"),
    "Project name": lambda bid: _text(bid.name, "name"),
    "Project location": lambda bid: _text(bid.location, "location"),
    "Solicitation or project number": lambda bid: _text(bid.project_id, "project ID"),
    "Customer (owner or agency)": lambda bid: _text(bid.owner_agency, "owner or agency"),
    "Bid price: total of the base lines": _price,
    "Bid guarantee: percent of the bid": _guarantee("penal_pct"),
    "Bid guarantee: amount": _guarantee("penal_sum"),
    **{name: _pay(name) for name in payfields.NAMES},  # B158
}


def _require_admin(user: AbstractBaseUser | AnonymousUser) -> None:
    if not is_administrator(user):
        raise FormRefused("only Administrators use the form mapper")


def read_fields(pdf: bytes) -> list[dict[str, str]]:
    """The fillable fields of a PDF, each Not mapped (Signature for /Sig), by name."""
    try:
        found = PdfReader(BytesIO(pdf)).get_fields() or {}
    except (PdfReadError, ValueError, OSError, KeyError) as error:
        raise FormRefused(f"not a readable PDF: {error}") from None
    rows = []
    for name, field in sorted(found.items()):
        ftype = str(field.get("/FT") or "")
        if not ftype:
            continue
        sig = ftype == "/Sig"
        label = str(field.get("/TU") or name.rsplit(".", 1)[-1])
        kind = FieldKind.SIGNATURE if sig else FieldKind.NOT_MAPPED
        rows.append({"pdf_field": name, "label": label, "kind": kind.value,
                     "bid_field": "" if sig else UNMAPPED, "type": ftype})  # fmt: skip
    if not rows:
        raise FormRefused("the PDF has no fillable fields")
    return rows


def upload_form(
    user: User, upload: UploadedFile[bytes], form_no: str, title: str, edition: str,
    attested_unclassified: bool,
) -> MappedForm:  # fmt: skip
    """Check the upload, store it in the Master Library and create the draft mapped form."""
    _require_admin(user)
    if not form_no.strip() or not title.strip():
        raise FormRefused("enter the form number and title")
    data = b"".join(upload.chunks())
    rows = read_fields(data)
    entry = LibraryEntry.objects.filter(folder=FOLDER, name=upload.name or "").first()
    if entry is not None and not MappedForm.objects.filter(library_version__entry=entry).exists():
        raise FormRefused("a library template already has this file name: rename the file")
    try:
        version = publish_version(user, FOLDER, upload, attested_unclassified)
    except LibraryRefused as refused:
        raise FormRefused(f"upload refused: {refused.reason}") from None
    if version.sha256 != hashlib.sha256(data).hexdigest():
        raise FormRefused("the stored file does not match the upload")
    with transaction.atomic():
        number = MappedForm.objects.select_for_update().count() + 1
        return MappedForm.objects.create(
            form_id=f"{PREFIX}{number:04d}", form_no=form_no.strip(), title=title.strip(),
            edition=edition.strip(), library_version=version, sha256=version.sha256,
            fields=rows, created_by=user,
        )  # fmt: skip


def _draft(form: MappedForm, user: User) -> None:
    _require_admin(user)
    if form.removed_at is not None:
        raise FormRefused("this form was removed from use")
    if form.published_at is not None:
        raise FormRefused("a published form is never changed: upload it again to remap it")


def set_mapping(form: MappedForm, user: User, choices: Mapping[str, tuple[str, str]]) -> None:
    """Map fields: pdf field -> (kind, bid field). Fields not named keep their mapping."""
    _draft(form, user)
    by_name = {row["pdf_field"]: row for row in form.fields}
    for name, (kind_text, bid_field) in choices.items():
        row = by_name.get(name)
        if row is None:
            raise FormRefused(f"{name} is not a field of this form")
        try:
            kind = FieldKind(kind_text)
        except ValueError:
            raise FormRefused(f"{name}: unknown field kind") from None
        if row["type"] == "/Sig" and kind is not FieldKind.SIGNATURE:
            raise FormRefused(f"{name} is a signature field: it is always left blank")
        if kind is FieldKind.FILL and bid_field not in SOURCES:
            raise FormRefused(f"{name}: choose the bid field that fills it")
        if kind is FieldKind.FILL and row["type"] != "/Tx":
            raise FormRefused(f"{name}: only text fields are filled from bid data")
        row["kind"] = kind.value
        row["bid_field"] = {FieldKind.FILL: bid_field, FieldKind.NOT_MAPPED: UNMAPPED}.get(kind, "")
    form.save()


def publish(form: MappedForm, user: User) -> None:
    """Publish the mapped form: bid teams can fill it; it is never edited again."""
    _draft(form, user)
    if not any(row["kind"] == FieldKind.FILL.value for row in form.fields):
        raise FormRefused("map at least one field to a bid field before publishing")
    form.published_by, form.published_at = user, timezone.now()
    form.save()


def mapped_form_map(form: MappedForm) -> FormMap:
    entries = tuple(
        FieldMapEntry(r["pdf_field"], r["label"], FieldKind(r["kind"]), r["bid_field"])
        for r in form.fields
    )
    return FormMap(form.form_id, form.form_no, form.edition, entries)


def remove(form: MappedForm, user: User) -> None:
    """Take a mapped form out of use (B154): bid teams are no longer offered it. The form, its
    file and every fill already made from it are kept (records are never deleted).
    TODO(design): 4C names no way to retire a mapped form; owner request 2026-12-28, so a SAMPLE
    test form can go once the company's real form is mapped."""
    _require_admin(user)
    if form.removed_at is not None:
        raise FormRefused("this form is already removed from use")
    form.removed_by, form.removed_at = user, timezone.now()
    form.save()


def published() -> list[MappedForm]:
    """The forms bid teams may fill: published and not removed from use."""
    rows = MappedForm.objects.filter(published_at__isnull=False, removed_at__isnull=True)
    return list(rows.order_by("form_id"))


def fill_mapped(bid: Bid, form_id: str, *, by: User) -> FilledForm:
    """Fill a published mapped form from the bid record (bid team)."""
    form = MappedForm.objects.filter(form_id=form_id, published_at__isnull=False).first()
    if form is not None and form.removed_at is not None:
        raise FormRefused(
            "this form was removed from use: ask an Administrator for the current one"
        )
    if form is None:
        raise FormRefused("unknown or unpublished customer form")
    _team(bid, by)
    data = (files_root() / form.library_version.path).read_bytes()
    if hashlib.sha256(data).hexdigest() != form.sha256:
        raise FormRefused(f"{form.form_id}: the library file does not match its hash")
    values: dict[str, FilledValue] = {}
    used = [r["bid_field"] for r in form.fields if r["kind"] == FieldKind.FILL.value]
    payfields.check_room(bid, used)
    pay = payfields.values(bid) if set(used) & set(payfields.NAMES) else {}  # worked out once
    for row in form.fields:
        if row["kind"] == FieldKind.FILL.value:
            name = row["bid_field"]
            found = pay.get(name) if name in payfields.NAMES else SOURCES[name](bid)
            if found is not None:
                values[row["pdf_field"]] = FilledValue(row["pdf_field"], found.value, found.source)
    return fill_form(mapped_form_map(form), data, values)
