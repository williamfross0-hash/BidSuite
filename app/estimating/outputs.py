"""Bid outputs, first part (design 7.9 Outputs, 4C Downloads; block B63b1, AT-E22).

Three of the 7.9 outputs, each generated for one bid version and stored as a bid file so
the Documents page lists it with version, date and download (4C):

- the internal estimate and basis of estimate (.xlsx);
- the compliance and evaluation cross-reference (.xlsx);
- the release decision record (PDF).

The version is recorded four ways: a bid_output row, the file name (_v<seq>), the hidden
_bidsuite sheet (workbooks) and the Read Me / header lines inside the file.

TODO(design): 7.9 and 4C name these outputs but give no contents: each is built only from
BidSuite records as described on its builder. The cross-reference format is not stated
(.xlsx here). Who generates outputs is not stated (the bid team, as on every bid page).
TODO(design): 7.9 "generated for a specific bid version": outputs are generated for the
bid's latest version only, because T1 and T5/T6 rows are kept per bid, not per version
(B59c2), so an earlier version's data cannot be rebuilt; outputs already generated for an
earlier version are kept. Per-prime outputs (B63b2) use the latest version of the prime's
chain (7.4 bid_version.bid_prime_id).
TODO(design): 4C malware scanning is for uploads; generated files are not scanned.
"""

import hashlib
import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from app.core.access import person_id
from app.core.files import files_root
from app.core.models import BidFile, User
from app.core.pdflock import html_to_pdf
from app.estimating import bidrecords, cuidesignation, evaluation
from app.estimating.contracts import BidType
from app.estimating.models import (
    Bid,
    BidApproval,
    BidCategory,
    BidOutput,
    BidPrime,
    BidVersion,
    ComplianceReq,
    ComplianceReqItem,
    EstimateLine,
    EvaluationFactor,
    PackageItem,
    QualificationClaim,
    ReleaseCheck,
    StepApproval,
    SubmissionSnapshot,
)
from app.estimating.rawdata import banner
from app.estimating.rawdatacells import FIELDS, UNKNOWN, Line, field, text_sheet, tracked
from app.estimating.reconcile import tracked as read_tracked
from app.estimating.release import latest_version
from app.estimating.reports import on_team
from app.estimating.workbook import _grid_data, _sheets
from app.estimating.workbooklive import live_book
from app.exports.contracts import Sheet, WorkbookMeta
from app.exports.live import LiveBook
from app.exports.xlsx import write_live_workbook, write_workbook
from app.rules.status import BidStatus

NONE = "None recorded"
WORDS = {
    "estimate-boe": "Internal estimate and basis of estimate",
    "compliance-xref": "Compliance and evaluation cross-reference",
    "release-record": "Release decision record",
}
FILE_STEM = {
    "estimate-boe": ("Internal_Estimate_and_BoE", "xlsx"),
    "compliance-xref": ("Compliance_Evaluation_Xref", "xlsx"),
    "release-record": ("Release_Decision_Record", "pdf"),
}
ESTIMATE_GRIDS = ("estimate", "markups", "bidform")  # T5, T6, T10 (B26b live formulas)
BOE_TRACKED = (
    ("qty", "Quantity"),
    ("prod_rate", "Production rate"),
    ("labor_hours", "Labor hours"),
    ("base_rate", "Base rate"),
    ("fringe", "Fringe"),
    ("burden_pct", "Burden %"),
    ("labor_cost", "Labor cost"),
    ("mat_unit_cost", "Material unit cost"),
    ("mat_cost", "Material cost"),
    ("equip_hours", "Equipment hours"),
    ("equip_rate", "Equipment rate"),
    ("equip_cost", "Equipment cost"),
    ("sub_cost", "Subcontract cost"),
    ("odc", "Other direct cost"),
    ("direct_cost", "Total direct cost"),
)
BOE_TEXT = (
    ("quantity_source", "Quantity source"),
    ("prod_basis", "Production basis"),
    ("wage_class", "Wage class"),
    ("wage_decision", "Wage decision"),
    ("mat_quote_id", "Material quote ID"),
    ("sub_level_id", "Subcontract level ID (T7)"),
    ("equip_id", "Equipment ID"),
    ("basis_notes", "Basis notes"),
    ("confidence", "Confidence"),
)
BOE_HEADERS = ("Item ID", "Description", *FIELDS)
XREF_HEADERS = (
    "Req ID",
    "Obligation",
    "Section/Page/Clause",
    "Due Phase",
    "Applicability",
    "Applicability Rationale",
    "Bid Destination",
    "Linked Item IDs",
    "Linked RFI ID",
    "Package Items (T11)",
    "Volumes",
    "Evaluation Factors",
    "Status",
    "Reviewer",
)
EVAL_HEADERS = ("Factor ID", "Factor", "Weight or Order", "Source Req ID", "Obligation", "Claims")


class OutputRefused(Exception):
    """The output cannot be generated: not on the bid team, no version, unknown kind."""


@dataclass(frozen=True)
class Context:
    bid: Bid
    version: BidVersion
    by: User
    at: datetime
    marking: str
    prime: BidPrime | None = None

    @property
    def version_words(self) -> str:
        return f"Version {self.version.seq} ({self.version.reason})"


def _name(user: User | None) -> str:
    return user.get_username() if user else UNKNOWN


def _cell(value: str) -> str:
    return value or NONE


def _read_me(ctx: Context, kind: str, note: str) -> Sheet:
    lines: list[Line] = [
        field("Output", WORDS[kind], source="BidSuite 7.9"),
        field("Bid", ctx.bid.bid_no),
        field("Bid name", ctx.bid.name),
        field("Bid version", ctx.version_words, source="bid_version"),
        field("Generated at", timezone.localtime(ctx.at).isoformat(timespec="minutes")),
        field("Generated by", _name(ctx.by)),
        field("Marking", ctx.marking or "No CUI, FCI or export-controlled category"),
        *(field(k, v, source="CUI designation (4C)") for k, v in cuidesignation.lines(ctx.bid)),
        field("Note", note),
    ]
    return text_sheet("output:readme", "Read Me", FIELDS, lines)


def _meta(ctx: Context, kind: str) -> WorkbookMeta:
    return WorkbookMeta(
        f"output-{kind}",
        str(ctx.bid.bid_id),
        ctx.bid.bid_no,
        ctx.version.seq,
        ctx.at,
        _name(ctx.by),
    )


def _basis(ctx: Context) -> Sheet:
    """One row per T5 line and value: value, marker, reason, source and as-of (5.1)."""
    rows: list[Line] = []
    for line in EstimateLine.objects.filter(bid=ctx.bid).order_by("item_id"):
        lead = (line.item_id, line.description or UNKNOWN)
        rows += [lead + tracked(label, read_tracked(line, name)) for name, label in BOE_TRACKED]
        rows += [lead + field(label, str(getattr(line, name) or "")) for name, label in BOE_TEXT]
        rows.append(lead + field("Material quote as of", str(line.mat_asof or "")))
        rows.append(lead + field("Estimator", _name(line.estimator) if line.estimator else ""))
    return text_sheet("output:boe", "Basis of Estimate", BOE_HEADERS, rows)


def internal_estimate(ctx: Context) -> bytes:
    """T5, T6 and T10 with B26b's live formulas and Price Check, a Read Me and a Basis of
    Estimate sheet. Kind "output-estimate-boe": the 7.9 import refuses it."""
    data = {k: v for k, v in _grid_data(ctx.bid).items() if k in ESTIMATE_GRIDS}
    sheets = _sheets(data)
    estimate = live_book(ctx.bid, data, {s.key: s for s in sheets})
    note = (
        "Estimate lines (T5) and indirects (T6) are kept per bid; T10 lines are this "
        "version's. Values keep their markers: Unknown is never 0."
    )
    front = (_read_me(ctx, "estimate-boe", note), _basis(ctx))
    live = LiveBook(estimate.lists, estimate.sheets, estimate.extra, front, ctx.marking)
    return write_live_workbook(_meta(ctx, "estimate-boe"), sheets, live)


def _join(values: Iterable[str]) -> str:
    return "; ".join(v for v in values if v)


def cross_reference(ctx: Context) -> bytes:
    """T1 requirements against this version's T11 package items and evaluation factors,
    and each evaluation factor with its source requirement and claims (7.3a.6)."""
    bid, version = ctx.bid, ctx.version
    reqs = {r.req_id: r for r in ComplianceReq.objects.filter(bid=bid).order_by("req_id")}
    items = PackageItem.objects.filter(bid=bid, version=version).order_by("pkg_item_id")
    factors = list(EvaluationFactor.objects.filter(bid=bid, version=version).order_by("factor_id"))
    rows: list[Line] = []
    for req_id, req in reqs.items():
        links = ComplianceReqItem.objects.filter(bid=bid, req_id=req_id).order_by("item_id")
        placed = [p for p in items if p.req_id == req_id]
        rows.append(
            (
                req_id,
                req.obligation,
                _cell(req.section_page_clause),
                _cell(req.due_phase),
                req.applicability,
                _cell(req.rationale),
                _cell(req.destination),
                _cell(_join(link.item_id for link in links)),
                _cell(req.rfi_id or ""),
                _cell(_join(f"{p.pkg_item_id} {p.item}" for p in placed)),
                _cell(_join(sorted({p.volume for p in placed}))),
                _cell(_join(f.factor_id for f in factors if f.source_req_id == req_id)),
                _cell(req.status),
                _name(req.reviewer) if req.reviewer else NONE,
            )
        )
    evals: list[Line] = []
    for f in factors:
        claims = QualificationClaim.objects.filter(bid=bid, version=version, factor_id=f.factor_id)
        source = reqs.get(f.source_req_id)
        evals.append(
            (
                f.factor_id,
                f.factor,
                _cell(f.weight_or_order),
                _cell(f.source_req_id),
                source.obligation if source else NONE,
                _cell(
                    _join(
                        f"{c.claim_id} ({c.claim_type}; evidence "
                        f"{'Yes' if c.evidence_attachment_id else 'No'}; "
                        f"{c.marker or 'reviewed'}; package {c.pkg_item_id or NONE})"
                        for c in claims.order_by("claim_id")
                    )
                ),
            )
        )
    note = "T1 rows are kept per bid; package items, factors and claims are this version's."
    sheets = (
        _read_me(ctx, "compliance-xref", note),
        text_sheet("output:xref", "Compliance", XREF_HEADERS, rows),
        text_sheet("output:evaluation", "Evaluation", EVAL_HEADERS, evals),
    )
    return write_workbook(_meta(ctx, "compliance-xref"), sheets)


def _status_words(bid: Bid, version: BidVersion) -> tuple[str, str, list[str]]:
    """(words, official status, hold reasons) for the version."""
    if version.status in (BidStatus.HOLD, BidStatus.READY):
        ev = evaluation.evaluation_for(bid)
        holds = [f"{h.text} (owner {h.owner}; clears when {h.clears})" for h in ev.hold_reasons]
        return ev.status_words, ev.status, holds
    return evaluation.STATUS_WORDS[BidStatus(version.status)], version.status, []


def _file_name(file_id: str) -> str:
    row = BidFile.objects.filter(file_id=int(file_id)).first() if file_id.isdigit() else None
    return f"{row.name} (rev {row.revision})" if row else NONE


def release_record_html(ctx: Context) -> str:
    """The HTML the release decision record PDF is drawn from (11.2a print layout)."""
    bid, version = ctx.bid, ctx.version
    words, official, holds = _status_words(bid, version)
    checks = list(
        ReleaseCheck.objects.filter(bid=bid, version=version)
        .select_related("evidence", "checked_by")
        .order_by("check_id")
    )
    approvals = BidApproval.objects.filter(bid=bid, version=version).select_related("evidence")
    pricing = StepApproval.objects.filter(bid=bid, step_id=7, cleared_at__isnull=True).order_by(
        "created_at"
    )
    snapshots = SubmissionSnapshot.objects.filter(bid=bid, version=version).order_by("frozen_at")
    context = {
        "ctx": ctx,
        "bid_type": BidType(bid.bid_type).label(),
        "prime": version.bid_prime.prime_name if version.bid_prime else "Not applicable",
        "words": words,
        "official": official,
        "holds": holds,
        "checks": [
            (c, c.result or "Not recorded", c.evidence.name if c.evidence else NONE) for c in checks
        ],
        "not_applicable": [c for c in checks if c.result == "N/A"],
        "approvals": approvals.order_by("created_at"),
        "step7": pricing,
        "receipt": _file_name(version.receipt_attachment_id),
        "snapshots": [(s, _file_name(s.package_zip_attachment_id)) for s in snapshots],
        "at": timezone.localtime(ctx.at).strftime("%d %b %Y %H:%M %Z"),
    }
    return render_to_string("estimating/release_record_pdf.html", context)


def release_record(ctx: Context) -> bytes:
    return html_to_pdf(release_record_html(ctx))


BUILDERS: dict[str, Callable[[Context], bytes]] = {
    "estimate-boe": internal_estimate,
    "compliance-xref": cross_reference,
    "release-record": release_record,
}
# B63b2: outputs made per prime (7.9 "per prime (bid_prime)"), and the 7.4 bid_prime
# column each one's file ID is written to (blank = the output has no column).
PER_PRIME: dict[str, str] = {}


def file_name(bid: Bid, version: BidVersion, kind: str, prime: BidPrime | None = None) -> str:
    """<Output>_<bid_no>[_<prime>]_v<seq>.<ext>: one name per output, prime and version,
    so a second output of the same version is the next revision on the Documents page."""
    stem, ext = FILE_STEM[kind]
    who = f"_{prime.prime_name}" if prime is not None else ""
    return re.sub(r"[^A-Za-z0-9._-]", "_", f"{stem}_{bid.bid_no}{who}_v{version.seq}.{ext}")


def _store(bid: Bid, name: str, data: bytes, by: User) -> BidFile:
    """Stored as an upload is (4C, B13a): once, unchanged, under the bid's folder by its
    sha256, with the bid's information categories; earlier revisions are superseded."""
    ref = str(bid.bid_id)
    sha256 = hashlib.sha256(data).hexdigest()
    folder = files_root() / ref
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with open(folder / sha256, "xb") as out:
            out.write(data)
        os.chmod(folder / sha256, 0o440)
    except FileExistsError:
        pass  # the same bytes are already stored for this bid
    categories = sorted(BidCategory.objects.filter(bid=bid).values_list("category", flat=True))
    earlier = list(
        BidFile.objects.select_for_update().filter(bid_ref=ref, name=name).order_by("-revision")
    )
    for row in earlier:
        if not row.superseded:
            row.superseded = True
            row.save(update_fields=["superseded"])
    return BidFile.objects.create(
        bid_ref=ref,
        name=name,
        revision=earlier[0].revision + 1 if earlier else 1,
        sha256=sha256,
        size=len(data),
        categories=categories,
        uploaded_by=person_id(by),
        path=f"{ref}/{sha256}",
    )


def _version(bid: Bid, kind: str, prime: BidPrime | None) -> BidVersion:
    """The bid's latest version, or for a per-prime output the latest of the prime's chain."""
    if kind not in PER_PRIME:
        if prime is not None:
            raise OutputRefused(f"The {WORDS[kind].lower()} is made for the bid, not a prime.")
        version = latest_version(bid)
        if version is None:
            raise OutputRefused("The bid has no version yet.")
        return version
    if prime is None or prime.bid_id != bid.bid_id:
        raise OutputRefused(f"Choose one of this bid's primes for the {WORDS[kind].lower()}.")
    try:
        return bidrecords.latest(bid, prime)
    except bidrecords.RecordRefused as exc:
        # B102: the chain is started on the New bid version page.
        raise OutputRefused(
            f"Prime {prime.prime_name} has no version chain yet: start it on the New bid "
            "version page."
        ) from exc


def generate(bid: Bid, kind: str, *, by: User, prime: BidPrime | None = None) -> BidOutput:
    """Generate one output for the bid's latest version (or the prime's); store it and
    record it. A per-prime output's file ID is also written to its 7.4 bid_prime column."""
    if kind not in BUILDERS:
        raise OutputRefused(f"Unknown output {kind!r}.")
    if not on_team(by, bid):
        raise OutputRefused("Only the bid's creator and team can generate its outputs.")
    version = _version(bid, kind, prime)
    ctx = Context(bid, version, by, timezone.now(), banner(bid), prime)
    data = BUILDERS[kind](ctx)
    with transaction.atomic():
        stored = _store(bid, file_name(bid, version, kind, prime), data, by)
        column = PER_PRIME.get(kind, "")
        if prime is not None and column:
            setattr(prime, column, str(stored.file_id))
            prime.updated_by = by
            prime.save()
        return BidOutput.objects.create(
            bid=bid, version=version, kind=kind, file=stored, sha256=stored.sha256, created_by=by
        )


def keep(bid: Bid, kind: str, stem: str, ext: str, data: bytes, *, by: User) -> BidOutput:
    """Store a document made for one record of the bid (an RFI, a change, a pay application;
    B157) and list it with the outputs. stem names the record."""
    if not on_team(by, bid):
        raise OutputRefused("Only the bid's creator and team can make its documents.")
    version = latest_version(bid)
    if version is None:
        raise OutputRefused("The bid has no version yet.")
    name = re.sub(r"[^A-Za-z0-9._-]", "_", f"{stem}_{bid.bid_no}.{ext}")
    with transaction.atomic():
        stored = _store(bid, name, data, by)
        return BidOutput.objects.create(
            bid=bid, version=version, kind=kind, file=stored, sha256=stored.sha256, created_by=by
        )


# B157: the words for kinds that are made on their own pages, not with a button on Outputs.
RECORD_WORDS = {
    "rfi-letter": "Request for information",
    "change-request": "Change order request",
    "pay-application": "Application for payment",
}


def outputs_for(bid: Bid) -> list[BidOutput]:
    """Every output generated for the bid, newest first."""
    rows = BidOutput.objects.filter(bid=bid).select_related("version", "file", "created_by")
    return list(rows.order_by("-created_at"))
