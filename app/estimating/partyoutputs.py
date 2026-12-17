"""Bid outputs, second part (design 7.9 Outputs, 7.4, 7.4f, 4D.4 B, 7.5, 5.1, 5.6; block
B63b2, AT-E22).

Five more 7.9 outputs, generated and stored through B63b1's outputs.generate() and
bid_output (each for one bid version, which it records):

- per prime (7.4 bid_prime), for the latest version of the prime's chain: the subcontract
  scope letter (PDF) and the flowdown review (.xlsx), whose file IDs are written to
  bid_prime.scope_letter_attachment_id / flowdown_review_attachment_id, and the post-bid
  price-cut request record (PDF, 7.4 price_cut_request);
- for a JV bid: the JV split record (PDF, 7.4 jv_detail, jv_partner);
- for a GMP bid (Q4): the GMP breakdown (.xlsx) with the five components, contingency
  owner, design basis, allowances and exclusions (4D.4 B GMP row, 7.5 GmpStrategy).

TODO(design): 7.9 names these outputs but gives no contents or file formats: letters and
records are PDF (4.1 "WeasyPrint for PDF reports and letters"), the review and breakdown
.xlsx; each is built only from the BidSuite records named on its builder.
TODO(design): 7.4f "the scope letter to each prime ... generated from qualification,
exclusion and scope_assignment (F-6)": no prices are shown, qualifications are the
disclosed ones for that prime or for no prime, exclusions the disclosed ones. The letter
is generated only; sending it is a 7.9c supplier message (not built here). 5.6 / 7.9c:
the letter is refused if it carries any supplier's name, quote number or quoted amount.
TODO(design): "flowdown review per prime": no table says which T1 rows a prime flows down,
so every T1 row of the bid is listed with the sub flowdown exceptions (7.4f
quote_flowdown_exception, level IDs only) recorded against it.
TODO(design): allowances, exclusions and T1 rows are kept per bid, not per version (B59c2),
so every version's output lists the same ones. The JV and GMP outputs are refused on a bid
that is not a JV bid / whose Q4 is not GMP.
"""

from collections.abc import Sequence

from django.template.loader import render_to_string
from django.utils import timezone

from app.estimating import cuidesignation, ethics, outputs, pricing, pricingterms, strategies
from app.estimating.contracts import BidRole
from app.estimating.models import (
    Allowance,
    BidPrime,
    ComplianceReq,
    Exclusion,
    JvDetail,
    PriceCutRequest,
    PricingTerm,
    Qualification,
    QuoteFlowdownException,
    ScopeAssignment,
)
from app.estimating.outputs import NONE, Context, OutputRefused, _cell, _meta, _name, _read_me
from app.estimating.rawdatacells import FIELDS, UNKNOWN, Line, field, text_sheet
from app.estimating.reports import money_text, total_text
from app.exports.xlsx import write_workbook
from app.rules.tracked import Marker, Tracked, total

KINDS = {  # kind: (words, file stem, extension, bid_prime column or "" / None = bid-level)
    "scope-letter": (
        "Subcontract scope letter",
        "Scope_Letter",
        "pdf",
        "scope_letter_attachment_id",
    ),
    "flowdown-review": (
        "Flowdown review",
        "Flowdown_Review",
        "xlsx",
        "flowdown_review_attachment_id",
    ),
    "price-cut-record": ("Post-bid price-cut request record", "Price_Cut_Record", "pdf", ""),
    "jv-split": ("JV split record", "JV_Split_Record", "pdf", None),
    "gmp-breakdown": ("GMP breakdown", "GMP_Breakdown", "xlsx", None),
}
GMP_KEYS = (  # 4D.4 B "gmp_component ×5" in the 7.5 GmpStrategy order
    ("gmp.cost_of_work", "Cost of work"),
    ("gmp.general_conditions", "General conditions"),
    ("gmp.fee", "Fee"),
    ("gmp.allowances", "Allowances"),
    ("gmp.contingency", "Contingency"),
)
GMP_TEXT = (
    ("gmp.contingency_owner", "Contingency owner"),
    ("design_basis.drawing_set", "Design basis drawing set"),
    ("design_basis.revision", "Design basis revision"),
    ("design_basis.maturity", "Design basis maturity"),
)
FLOWDOWN_HEADERS = (
    "Req ID",
    "Obligation",
    "Section/Page/Clause",
    "Applicability",
    "Applicability Rationale",
    "Bid Destination",
    "Status",
    "Reviewer",
    "Sub flowdown exceptions (T7 level: exception)",
)
ALLOWANCE_HEADERS = ("Allowance ID", "Item ID", "Description", "Basis", "Amount", "Owner", "In GMP")
EXCLUSION_HEADERS = ("Exclusion ID", "Item ID", "Description", "Reason", "Owner")


def _prime(ctx: Context) -> BidPrime:
    if ctx.prime is None:  # outputs.generate() checks this first
        raise OutputRefused("Choose a prime.")
    return ctx.prime


def _pdf(html: str) -> bytes:
    from weasyprint import HTML  # type: ignore[import-untyped]  # loaded for PDFs (needs Pango)

    pdf: bytes = HTML(string=html).write_pdf()
    return pdf


Section = tuple[str, str, tuple[str, ...], Sequence[Line]]  # id, heading, columns, rows


def record_html(
    ctx: Context, kind: str, header: list[tuple[str, str]], sections: list[Section]
) -> str:
    """The HTML a PDF output is drawn from: header rows, then (id, heading, columns, rows)
    tables; the marking banner is in the page header and footer (4C)."""
    context = {
        "ctx": ctx,
        "title": outputs.WORDS[kind],
        "header": [
            ("Bid", f"{ctx.bid.bid_no} – {ctx.bid.name}"),
            ("Bid version", ctx.version_words),
            *header,
            ("Marking", ctx.marking or "No CUI, FCI or export-controlled category"),
            *cuidesignation.lines(ctx.bid),  # B107: the designation indicator (4C)
            ("Generated", f"{timezone.localtime(ctx.at):%d %b %Y %H:%M %Z} by {_name(ctx.by)}"),
        ],
        "sections": sections,
    }
    return render_to_string("estimating/output_record_pdf.html", context)


def _yes(flag: bool | None) -> str:
    return UNKNOWN if flag is None else ("Yes" if flag else "No")


def _exclusions(ctx: Context) -> list[Line]:
    rows = Exclusion.objects.filter(bid=ctx.bid, disclosed_in_package=True)
    return [
        (e.exclusion_id, e.item_id or e.bid_item or NONE, e.description, e.reason, e.owner)
        for e in rows.order_by("exclusion_id")
    ]


# ---- per prime ------------------------------------------------------------------------
def scope_letter_html(ctx: Context) -> str:
    """7.4f F-6: the version's scope assignments, the disclosed qualifications for this
    prime or for every prime, and the disclosed exclusions. No prices, no quote data."""
    prime = _prime(ctx)
    assigned = ScopeAssignment.objects.filter(bid=ctx.bid, version=ctx.version)
    quals = Qualification.objects.filter(bid=ctx.bid, version=ctx.version, disclosed=True)
    quals = quals.filter(bid_prime__isnull=True) | quals.filter(bid_prime=prime)
    sections: list[Section] = [
        (
            "scope",
            "Scope by item",
            ("Item ID", "Package", "Performer", "Furnish", "Install", "Test", "Warrant"),
            [
                (
                    a.item_id,
                    a.package_id or NONE,
                    a.performer,
                    a.furnish,
                    a.install,
                    a.test,
                    a.warrant,
                )  # fmt: skip
                for a in assigned.order_by("item_id")
            ],
        ),
        (
            "qualifications",
            "Qualifications, clarifications, assumptions and substitutions",
            ("ID", "Kind", "Text", "Applies to"),
            [(q.qual_id, q.kind, q.text, _cell(q.applies_to)) for q in quals.order_by("qual_id")],
        ),
        ("exclusions", "Exclusions", EXCLUSION_HEADERS, _exclusions(ctx)),
    ]
    header = [("To (prime)", prime.prime_name), ("Scope offered", prime.scope_offered)]
    return record_html(ctx, "scope-letter", header, sections)


def scope_letter(ctx: Context) -> bytes:
    html = scope_letter_html(ctx)
    found = ethics.foreign_supplier_content(html, ctx.bid, _prime(ctx).prime_name)
    if found:  # 5.6, 7.9c: never another supplier's price, quote number or name
        raise OutputRefused("The scope letter would carry " + "; ".join(found) + ".")
    return _pdf(html)


def flowdown_review(ctx: Context) -> bytes:
    """Every T1 row of the bid with the sub flowdown exceptions recorded against it."""
    exceptions = QuoteFlowdownException.objects.filter(bid=ctx.bid).order_by("level_id")
    rows: list[Line] = []
    for req in ComplianceReq.objects.filter(bid=ctx.bid).order_by("req_id"):
        mine = [f"{x.level_id}: {x.exception}" for x in exceptions if x.req_id == req.req_id]
        rows.append(
            (
                req.req_id,
                req.obligation,
                _cell(req.section_page_clause),
                req.applicability,
                _cell(req.rationale),
                _cell(req.destination),
                _cell(req.status),
                _name(req.reviewer) if req.reviewer else NONE,
                _cell("; ".join(mine)),
            )
        )
    prime = _prime(ctx)
    note = (
        f"Flowdown review for prime {prime.prime_name}: every T1 requirement of the bid "
        "(kept per bid) and the exceptions subcontractors took to it."
    )
    sheets = (
        _read_me(ctx, "flowdown-review", note),
        text_sheet("output:flowdown", "Flowdown Review", FLOWDOWN_HEADERS, rows),
    )
    return write_workbook(_meta(ctx, "flowdown-review"), sheets)


def price_cut_html(ctx: Context) -> str:
    """7.4 price_cut_request: each request of the prime, its decision and approval record."""
    prime = _prime(ctx)
    found = PriceCutRequest.objects.filter(bid_prime=prime).select_related(
        "version", "decision_approval__evidence"
    )
    rows = []
    for r in found.order_by("received_at", "created_at"):
        a = r.decision_approval
        record = "Not decided (Pending)"
        if a is not None:
            evidence = a.evidence.name if a.evidence else NONE
            record = f"{a.official_name} ({a.designation}) on {a.on}, evidence {evidence}"
        rows.append(
            (
                f"Version {r.version.seq}" if r.version else UNKNOWN,
                f"{timezone.localtime(r.received_at):%d %b %Y %H:%M}" if r.received_at else UNKNOWN,
                r.request,
                r.decision,
                _cell(r.basis),
                record,
                outputs._file_name(r.scope_change_attachment_id),
            )
        )
    columns = ("On version", "Received", "Request", "Decision", "Basis", "Pricing Approver",
               "Scope change in writing")  # fmt: skip
    sections: list[Section] = [("requests", "Price-cut requests", columns, rows)]
    return record_html(ctx, "price-cut-record", [("Prime", prime.prime_name)], sections)


def price_cut_record(ctx: Context) -> bytes:
    return _pdf(price_cut_html(ctx))


# ---- JV and GMP -----------------------------------------------------------------------
def jv_split_html(ctx: Context) -> str:
    """7.4 jv_detail and jv_partner: who the JV is and how work, risk and shares split."""
    if ctx.bid.role != BidRole.JV.value:
        raise OutputRefused("The JV split record is for JV bids only.")
    jv = JvDetail.objects.filter(bid=ctx.bid).first()
    if jv is None:
        raise OutputRefused("The bid has no JV detail yet.")
    partners = list(jv.partners.order_by("partner"))
    shares = total(getattr(p, "share") for p in partners)  # noqa: B009 (TrackedField)
    rows = [
        (
            p.partner,
            p.share_text(),
            _cell(p.work_split),
            _cell(p.risk_split),
            _cell(p.registration_verified),
        )  # fmt: skip
        for p in partners
    ]
    share_total = (
        f"{(shares.known_subtotal * 100).normalize():f} %"
        if shares.complete
        else f"Unknown – {(shares.known_subtotal * 100).normalize():f} % known + "
        f"{shares.unknown_count} Unknown"
    )
    rows.append(("Total of shares", share_total, "", "", ""))
    header = [
        ("JV legal name", jv.jv_legal_name),
        ("JV registration", jv.jv_registration or UNKNOWN),
        ("Managing partner", jv.managing_partner),
        ("Signing partner", jv.signing_partner),
    ]
    columns = ("Partner", "Share", "Work split", "Risk split", "Registration verified")
    sections: list[Section] = [("partners", "Partners", columns, rows)]
    return record_html(ctx, "jv-split", header, sections)


def jv_split(ctx: Context) -> bytes:
    return _pdf(jv_split_html(ctx))


def _money(label: str, t: Tracked, source: str) -> Line:
    """A money row rounded half-up to the cent (5.1), with its marker, reason and as-of."""
    marker = "" if t.marker is Marker.NONE else t.marker.value
    as_of = str(t.as_of) if t.as_of else ""
    return (label, money_text(t), marker, t.reason or "", source, as_of)


def _term(found: list[PricingTerm], key: str) -> PricingTerm | None:
    return next((r for r in found if r.field_key == key), None)


def gmp_breakdown(ctx: Context) -> bytes:
    """4D.4 B GMP row: the five components (5.1 cents) and their total, contingency owner,
    design basis, allowances reconciled to the Allowances component, and exclusions."""
    routing = getattr(ctx.bid, "routing", None)
    if routing is None or routing.q4_payment.strip() != "GMP":
        raise OutputRefused("The GMP breakdown is for bids whose payment type (Q4) is GMP.")
    found = pricingterms.terms(ctx.bid, "GMP", ctx.version)
    amounts: list[Tracked] = []
    lines: list[Line] = []
    for key, label in GMP_KEYS:
        row = _term(found, key)
        t: Tracked = getattr(row, "value") if row else Tracked.unknown(NONE)  # noqa: B009
        amounts.append(t)
        source = row.source_ref if row and row.source_ref else key
        lines.append(_money(label, t, source))
    lines.append(field("GMP total", total_text(total(amounts)), source="total() of the five"))
    for key, label in GMP_TEXT:
        row = _term(found, key)
        lines.append(field(label, row.text_value if row else "", source=key))
    allowances = list(Allowance.objects.filter(bid=ctx.bid).order_by("allowance_id"))
    in_gmp = total(getattr(a, "amount") for a in allowances if a.in_gmp)  # noqa: B009
    listed = amounts[3]
    agree = in_gmp.complete and listed.value is not None
    agree = agree and in_gmp.as_tracked().to_cents().value == listed.to_cents().value
    lines.append(field("Allowances in GMP (total)", total_text(in_gmp), source="allowance"))
    lines.append(field("Allowances reconciled to the GMP breakdown", "Yes" if agree else "No"))
    holds = [f.message for f in strategies.GmpStrategy().validate(pricing.context_for(ctx.bid))]
    lines += [field("Hold", h, source="7.5 GmpStrategy") for h in holds]
    allowance_rows: list[Line] = []
    for a in allowances:
        amount: Tracked = getattr(a, "amount")  # noqa: B009 (TrackedField property)
        in_or_out = _yes(a.in_gmp)
        allowance_rows.append(
            (
                a.allowance_id,
                a.item_id or NONE,
                a.description,
                a.basis,
                money_text(amount),
                a.owner,
                in_or_out,
            )  # fmt: skip
        )
    note = "GMP inputs are this version's; allowances and exclusions are kept per bid."
    sheets = (
        _read_me(ctx, "gmp-breakdown", note),
        text_sheet("output:gmp", "GMP Breakdown", FIELDS, lines),
        text_sheet("output:allowances", "Allowances", ALLOWANCE_HEADERS, allowance_rows),
        text_sheet("output:exclusions", "Exclusions", EXCLUSION_HEADERS, _exclusions(ctx)),
    )
    return write_workbook(_meta(ctx, "gmp-breakdown"), sheets)


BUILDERS = {
    "scope-letter": scope_letter,
    "flowdown-review": flowdown_review,
    "price-cut-record": price_cut_record,
    "jv-split": jv_split,
    "gmp-breakdown": gmp_breakdown,
}


def load() -> None:
    """Called by apps.py: registers the five outputs with outputs.generate()."""
    for kind, (words, stem, ext, column) in KINDS.items():
        outputs.WORDS[kind] = words
        outputs.FILE_STEM[kind] = (stem, ext)
        outputs.BUILDERS[kind] = BUILDERS[kind]
        if column is not None:
            outputs.PER_PRIME[kind] = column
