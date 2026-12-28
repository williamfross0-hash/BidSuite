"""The pypdf form filler and the field maps of SF 1442, SF 24, SF 30, SF 18 and SF 1449
(design 7.10; B31b, B32a).

7.10: "The program fills fields only: signatures, bond execution and certifications stay with
the Authorized Official and the surety." fill_form() writes only FILL fields, never a field
of a NEVER_FILLED or Government kind, and lists every other fillable field it left blank
with the bid field that would fill it (7.10 form fill review; AT-F3 is a later block).

A field map is built from the register edition's own field list (field_map): the names are
checked against the SHA-256 of the edition's sorted field names, so a file of another
edition is refused (B31a: "an SF 30 without the Rev. 11/2016 fields is refused").
"""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from io import BytesIO

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError

from app.forms.contracts import (
    NEVER_FILLED,
    BlankField,
    FieldKind,
    FieldMapEntry,
    FilledForm,
    FilledValue,
    FormMap,
    FormRefused,
)

CONTACT = "Business unit registration: address and contact"  # B156
NOT_HELD = "Unknown: 7.10 names no bid field for it"  # TODO(design), see B31b BLOCKNOTES


@dataclass(frozen=True)
class Spec:
    """One edition: the fields named by item, and the kind of every other field."""

    form_id: str
    named: Mapping[str, tuple[str, FieldKind, str]]  # pdf field -> (item label, kind, bid field)
    rest: FieldKind  # kind of an unnamed text or button field
    rest_prefix: Mapping[str, FieldKind]  # field-name prefix -> kind, checked before rest


def _held(label: str) -> tuple[str, FieldKind, str]:
    """An address or telephone field, filled from the registration (B156, BS-085)."""
    return (label, FieldKind.FILL, CONTACT)


def _not_held(label: str) -> tuple[str, FieldKind, str]:
    return (label, FieldKind.NOT_MAPPED, NOT_HELD)


P2 = "topmostSubform[0].Page2[0]."
SF1442 = Spec(
    form_id="FL-010",
    named={
        P2 + "NameofOfferor[0]": (  # B141 (BS-037), B156
            "14 Name and address of offeror",
            FieldKind.FILL,
            "Legal name: JV record or the unit's registration",
        ),
        P2 + "TelephoneNo\\.[0]": _held("15 Telephone number"),
        P2 + "CodeField[0]": _not_held("14 Code"),
        P2 + "FacilityCode[0]": _not_held("14 Facility code"),
        P2 + "RemittanceAddress[0]": _not_held("16 Remittance address"),
        P2 + "Amounts[0]": (
            "17 Amounts",
            FieldKind.FILL,
            "Bid form (T10): the approved price of each bid line",
        ),
        P2 + "CalendarDays2[0]": (
            "17 Calendar days to accept",
            FieldKind.FILL,
            "Offer data: acceptance period",
        ),
        P2 + "NameandTitle[0]": (
            "20a Name and title of signer",
            FieldKind.FILL,
            "Authorized Official + Offer data: signer title",
        ),
        P2 + "OfferDate[0]": ("20c Offer date", FieldKind.FILL, "Offer data: offer date"),
    }
    | {
        P2 + f"Amendment{part}{n}[0]": (
            f"19 Amendment {n} {part.lower()}",
            FieldKind.FILL,
            f"Amendment acknowledgment {n}: {part.lower()}",
        )
        for n in range(1, 11)
        for part in ("No", "Date")
    },  # fmt: skip
    rest=FieldKind.GOVERNMENT,  # items 1-13 and 21-31: "To be completed by the Government"
    rest_prefix={},
)

S0 = "form1[0].#subform[0]."
PENAL = "Release inputs: penal sum, or the cap of a capped percentage"
SF24 = Spec(
    form_id="FL-002",
    named={
        S0 + "princple[0]": (
            "Principal (legal name and business address)",
            FieldKind.FILL,
            "Legal name: JV record or the unit's registration",
        ),
        S0 + "BIDDATE[0]": ("Bid identification: bid date", FieldKind.FILL, "Bid due date"),
        S0 + "FORCONSTRUCTION[0]": (
            "Bid identification: for",
            FieldKind.FILL,
            "Bid record (construction bid)",
        ),
        # B141 (BS-037): the penal sum as the release inputs give it
        S0 + "PERCENTBID[0]": (
            "Penal sum: percent of bid price",
            FieldKind.FILL,
            "Release inputs: penal sum (% of the bid)",
        ),
        S0 + "MILLIONS[0]": ("Penal sum: millions", FieldKind.FILL, PENAL),
        S0 + "THOUSANDS[0]": ("Penal sum: thousands", FieldKind.FILL, PENAL),
        S0 + "HUNDERDS[0]": ("Penal sum: hundreds", FieldKind.FILL, PENAL),
        S0 + "CENTS[0]": ("Penal sum: cents", FieldKind.FILL, PENAL),
        S0 + "INVITATIONNO[0]": (
            "Bid identification: invitation number",
            FieldKind.FILL,
            "The solicitation number on the imported SF 30 (item 9A)",
        ),
        S0 + "DATEBONDEX[0]": ("Date bond executed", FieldKind.BOND_EXECUTION, ""),
        "form1[0].#subform[2].exceedollas[0]": _not_held("Penal sum: not to exceed (dollars)"),
    },  # fmt: skip
    rest=FieldKind.BOND_EXECUTION,  # #subform[1] and [2]: principal and surety execution
    rest_prefix={S0: FieldKind.NOT_MAPPED},  # state, organization type, surety, penal sum
)

P1 = "topmostSubform[0].Page1[0]."
SF30 = Spec(
    form_id="FL-008",
    named={
        P1 + "NameandTitleSigner[0]": (
            "15A Name and title of signer",
            FieldKind.FILL,
            "Authorized Official + Offer data: signer title",
        ),
        P1 + "DateSigned[0]": _not_held("15C Date signed"),
    },  # fmt: skip
    rest=FieldKind.GOVERNMENT,  # the SF 30 is issued filled by the Government
    rest_prefix={},
)

SCHEDULE = "Service quote lines (7.11, block B33)"  # TODO(design): 7.10 "from the service quote"


def _schedule(label: str) -> tuple[str, FieldKind, str]:
    return (label, FieldKind.NOT_MAPPED, SCHEDULE)


Q1 = "topmostSubform[0].Page1[0]."
SF18 = Spec(
    form_id="FL-001",
    named={
        Q1 + "NameOfQuoter[0]": (
            "13a Name of quoter",
            FieldKind.FILL,
            "Legal name: JV record or the unit's registration",
        ),
        Q1 + "DateOfQuotation[0]": (
            "15 Date of quotation",
            FieldKind.FILL,
            "Offer data: offer date",
        ),
        Q1 + "NameOfSigner[0]": ("16a Name of signer", FieldKind.FILL, "Authorized Official"),
        Q1 + "Title[0]": ("16c Title of signer", FieldKind.FILL, "Offer data: signer title"),
        Q1 + "StreetAddress3[0]": _held("13b Quoter street address"),
        Q1 + "Country[0]": _not_held("13c Quoter country"),
        Q1 + "City3[0]": _held("13d Quoter city"),
        Q1 + "State3[0]": _held("13e Quoter state"),
        Q1 + "ZipCode3[0]": _held("13f Quoter ZIP code"),
        Q1 + "AreaCode2[0]": _not_held("16b Signer telephone area code"),
        Q1 + "Number2[0]": _not_held("16b Signer telephone number"),
        Q1 + "CalendarDays10[0]": _not_held("12a Discount, 10 calendar days (%)"),
        Q1 + "CalendarDays20[0]": _not_held("12b Discount, 20 calendar days (%)"),
        Q1 + "CalendarDays30[0]": _not_held("12c Discount, 30 calendar days (%)"),
        Q1 + "NumberDays[0]": _not_held("12d Discount, calendar days (number)"),
        Q1 + "Percentage[0]": _not_held("12d Discount, calendar days (%)"),
    }
    | {Q1 + f"ItemNumber[{n}]": _schedule(f"11 Line {n + 1} item number") for n in range(18)}
    | {
        Q1 + f"SuppliesServices[{n}]": _schedule(f"11 Line {n + 1} supplies/services")
        for n in range(18)
    }
    | {Q1 + f"Unit[{n}]": _schedule(f"11 Line {n + 1} unit") for n in range(18)}
    | {
        Q1 + f"{col}{n}[0]": _schedule(f"11 Line {n} {label}")
        for n in range(1, 19)
        for col, label in (
            ("Quantity", "quantity"),
            ("UnitPrice", "unit price"),
            ("Amount", "amount"),
        )
    },  # fmt: skip
    rest=FieldKind.GOVERNMENT,  # items 1-10 and the page numbers: issued by the buyer
    rest_prefix={},
)


def _page(n: int) -> str:
    return "topmostSubform[0].Page1[0]." if n <= 8 else "topmostSubform[0].Page2[0]."


R1 = "topmostSubform[0].Page1[0]."
SF1449 = Spec(
    form_id="FL-012",
    named={
        R1 + "contractoraddress[0]": (
            "17a Contractor/offeror (name and address)",
            FieldKind.FILL,
            "Legal name: JV record or the unit's registration",
        ),
        R1 + "signername[0]": ("30b Name of signer", FieldKind.FILL, "Authorized Official"),
        R1 + "signertitle[0]": ("30b Title of signer", FieldKind.FILL, "Offer data: signer title"),
        R1 + "contractorcode[0]": _not_held("17a Contractor/offeror code"),
        R1 + "TextField1[0]": _not_held("17a Facility code"),
        R1 + "TextField1[1]": _held("17a Telephone number"),
        R1 + "bremittanceisdifferent[0]": _not_held("17b Remittance address is different"),
        R1 + "Date[1]": _not_held("30c Date signed"),
    }
    | {
        _page(n) + f"{col}{n}[0]": _schedule(f"{item} Line {n} {label}")
        for n in range(1, 37)
        for col, item, label in (
            ("ITEMNUM", "19", "item number"),
            ("schedule", "20", "schedule of supplies/services"),
            ("quantity", "21", "quantity"),
            ("unit", "22", "unit"),
            ("unitprice", "23", "unit price"),
            ("amount", "24", "amount"),
        )
    },  # fmt: skip
    rest=FieldKind.GOVERNMENT,  # items 1-16, 18, 25-29 and 31-42: completed by the Government
    rest_prefix={},
)

# SHA-256 of each shipped edition's sorted terminal field names (library/forms/Federal).
_SHA = {
    "FL-010": "fdca6f128fef11e40e0387dc274d93591abaa85c7a11c3eafd5ce26c7936c7af",  # noqa: E501 # pragma: allowlist secret
    "FL-002": "65cedd906a16a6cc2a7c3a82ac4e3dd0f4a7bb0204e2334984bf3a745bef4b52",  # noqa: E501 # pragma: allowlist secret
    "FL-008": "6edabf4d67709d55a75ea4e6812545d981b7e28507563a08f20811f1a103675d",  # noqa: E501 # pragma: allowlist secret
    "FL-001": "4c833e32854fbe15994ccfd28aca3b88c6b49f2baafbd5482344ce12d09744ec",  # noqa: E501 # pragma: allowlist secret
    "FL-012": "46989b9e75091e4127e2b6e6daee2b12c2c3c66f61d63dc831f12c7be79392d4",  # noqa: E501 # pragma: allowlist secret
}
SPECS = {spec.form_id: spec for spec in (SF1442, SF24, SF30, SF18, SF1449)}


def _read(pdf: bytes) -> dict[str, str | None]:
    """Terminal fields of a PDF: qualified name -> field type."""
    try:
        fields = PdfReader(BytesIO(pdf)).get_fields() or {}
    except (PdfReadError, ValueError, OSError) as error:
        raise FormRefused(f"not a readable PDF: {error}") from None
    return {name: f.get("/FT") for name, f in fields.items() if f.get("/FT") is not None}


def _values(pdf: bytes) -> dict[str, str]:
    fields = PdfReader(BytesIO(pdf)).get_fields() or {}
    return {name: str(f.get("/V") or "") for name, f in fields.items() if f.get("/FT")}


def names_sha256(pdf: bytes) -> str:
    return hashlib.sha256("\n".join(sorted(_read(pdf))).encode()).hexdigest()


def field_map(form_id: str, form_no: str, edition: str, pdf: bytes) -> FormMap:
    """The FormMap of one register edition; refuses a file of any other edition."""
    spec = SPECS.get(form_id)
    if spec is None:
        raise FormRefused(f"no field map for {form_id}")
    if names_sha256(pdf) != _SHA[form_id]:
        raise FormRefused(f"the file does not have the fields of {form_no} {edition}")
    entries = []
    for name, ftype in sorted(_read(pdf).items()):
        if ftype == "/Sig":
            entries.append(FieldMapEntry(name, "Signature", FieldKind.SIGNATURE, ""))
        elif name in spec.named:
            label, kind, bid_field = spec.named[name]
            entries.append(FieldMapEntry(name, label, kind, bid_field))
        else:
            kind = next((k for p, k in spec.rest_prefix.items() if name.startswith(p)), spec.rest)
            bid_field = NOT_HELD if kind is FieldKind.NOT_MAPPED else ""
            entries.append(FieldMapEntry(name, name.rsplit(".", 1)[-1], kind, bid_field))
    return FormMap(form_id, form_no, edition, tuple(entries))


def fill_form(form: FormMap, pdf: bytes, values: Mapping[str, FilledValue]) -> FilledForm:
    """Fill the FILL fields given; never write any other kind (FillForm contract)."""
    present = _read(pdf)
    if set(present) != {entry.pdf_field for entry in form.fields}:
        raise FormRefused(f"the file does not have the fields of {form.form_no} {form.edition}")
    before = _values(pdf)
    writes: dict[str, str] = {}
    filled: list[FilledValue] = []
    blanks: list[BlankField] = []
    for entry in form.fields:
        given = values.get(entry.pdf_field)
        if entry.kind is FieldKind.FILL and given is not None and given.value:
            writes[entry.pdf_field] = given.value
            filled.append(given)
        elif entry.kind in (FieldKind.FILL, FieldKind.NOT_MAPPED) and not before[entry.pdf_field]:
            reason = "no value in the bid record" if entry.kind is FieldKind.FILL else NOT_HELD
            blanks.append(BlankField(entry.pdf_field, entry.label, entry.bid_field, reason))
    writer = PdfWriter(clone_from=PdfReader(BytesIO(pdf)))
    for page in writer.pages:
        writer.update_page_form_field_values(page, writes, auto_regenerate=False)
    writer.set_need_appearances_writer(True)
    out = BytesIO()
    writer.write(out)
    data = out.getvalue()
    after = _values(data)
    for entry in form.fields:
        if entry.pdf_field not in writes and after[entry.pdf_field] != before[entry.pdf_field]:
            raise FormRefused(f"{entry.pdf_field} changed but is not a field to fill")
        if entry.pdf_field in writes and after[entry.pdf_field] != writes[entry.pdf_field]:
            raise FormRefused(f"{entry.pdf_field} was not filled")
    never = tuple(e.pdf_field for e in form.fields if e.kind in NEVER_FILLED)
    return FilledForm(
        form.form_id, form.form_no, form.edition, data, tuple(filled), tuple(blanks), never
    )
