"""B7 Award handoff pack (block B49c; design 7.9b B7, 7.12, 4D.5 G-14, 5.1, AT-RP13).

The pack is made only from an accepted award-setup record (B49a): while award.state(bid) is
not accepted it is refused with the reasons the setup is open. It is one bid-team report
(reports.run_bid), so it downloads as one workbook and one PDF holding the same rows, is
permission-checked and logged (report_run + download log), and carries the bid's marking
banner at the top and bottom of every page and sheet.

Sections, all from the awarded version (the version the award setup names) or the bid:
contract record and key dates (7.12), approved bid-to-award differences (manual and EST-16),
post-award bonds and insurance (open ones flagged), scope assignments and exclusions,
budget by cost code (T5 direct cost), quotes carried (selected T7 quotes), risks (T9),
deliverables (T1 requirements due in Performance) with the Purchasing submittal and CDRL
list (9.6), and the 7.12 schedule of values (sov.py). Every total is total(); Unknown is
never shown as zero (5.1).

TODO(design): 7.9b B7 "budget by cost code": built as T5 direct cost by T5 cost code (blank
= "Unknown"); indirects and markups (T6) are bid-level and are given as one line each.
Recommended: confirm in 7.9b whether the budget is direct cost or price by cost code.
TODO(design): 7.9b B7 "deliverables and the submittal and CDRL list": built as T1 rows with
Due Phase "Performance" that are not Inapplicable, plus the current Purchasing Submittal
revisions (9.6 kinds), which exist only once Purchasing has started. Recommended: confirm.
TODO(design): 7.12 / B49a: bonds and insurance are not required before acceptance; an item
is listed as open when it has no evidence file or its due date is not a cited known date.
TODO(design): CUI marking guide (knowledge/CUI_Markings_for_ML2_Vendors.pdf): the banner is
the bid's 4C category names in capitals; no designation block (Controlled by, category,
dissemination, POC) and no ITAR / EAR notice, because BidSuite holds no CUI category codes,
export-control flag or POC. Recommended: a rules/core contract block for those fields and one
shared marking builder used by every export.
"""

from collections.abc import Mapping

from django.apps import apps

from app.core.models import User
from app.estimating import award, sov
from app.estimating.models import (
    AwardDifference,
    AwardObligation,
    AwardSetup,
    Bid,
    BidVersion,
    ComplianceReq,
    EstimateLine,
    Exclusion,
    QuoteLevel,
    Risk,
    ScopeAssignment,
)
from app.estimating.reconcile import tracked
from app.estimating.reports import (
    BidReport,
    ReportRefused,
    ReportTable,
    money_text,
    register_bid,
    total_text,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked, TrackedDate, total

KEY = "B7"
HEADERS = ("Section", "ID", "Description", "Owner or party", "Value", "Detail")
Row = tuple[str, str, str, str, str, str]


def _person(user: User | None) -> str:
    return user.get_username() if user is not None else ""


def date_text(t: TrackedDate) -> str:
    """A TrackedDate in words: the date (Not verified written after it) or the marker."""
    if t.value is None:
        return str(t.marker.value)
    marked = f" ({t.marker.value})" if t.marker is not Marker.NONE else ""
    return f"{t.value.isoformat()}{marked}"


def accepted_setup(bid: Bid) -> AwardSetup:
    """The bid's accepted award setup, or ReportRefused with why it is still open (G-14)."""
    st = award.state(bid)
    setup = award.setup_of(bid)
    if not st.accepted or setup is None:
        why = "; ".join(st.reasons)
        raise ReportRefused(
            f"The award handoff pack is made only from an accepted award setup (7.12): {why}."
        )
    return setup


def contract_rows(setup: AwardSetup) -> list[Row]:
    s = "Contract (7.12)"
    rows: list[Row] = [
        (s, "Contract number", setup.contract_number or "Unknown", "", "", ""),
        (s, "Contract type", setup.contract_type or "Unknown", "", "", ""),
        (s, "Award document (T2)", setup.award_doc_id, "", "", f"version {setup.version.seq}"),
        (s, "Terms accepted", "Contracts Lead", _person(setup.terms_accepted_by), "",
         str(setup.terms_accepted_at or "")),
        (s, "Setup accepted", "Bid Manager", _person(setup.accepted_by), "",
         str(setup.accepted_at or "")),
    ]  # fmt: skip
    for name, label in (
        ("notice_to_proceed", "Notice to proceed"),
        ("contract_start", "Contract start"),
        ("contract_completion", "Contract completion"),
    ):
        value: TrackedDate = getattr(setup, name)
        rows.append(("Key dates (7.12)", label, label, "", date_text(value), ""))
    ld: Tracked = getattr(setup, "ld_rate")  # noqa: B009
    basis = setup.ld_rate_basis or "Unknown"
    rows.append(("Key dates (7.12)", "LD rate", "Liquidated damages", "", money_text(ld), basis))
    return rows


def difference_rows(bid: Bid) -> list[Row]:
    """Every difference (all are approved once the setup is accepted)."""
    rows: list[Row] = []
    diffs = AwardDifference.objects.filter(bid=bid).select_related("owner").order_by("diff_no")
    for d in diffs:
        approved = f"Bid Manager {_person(d.manager_approved_by)}"
        if d.price_differs:
            approved += f"; Pricing Approver {_person(d.pricing_approved_by)}"
        text = f"{d.area}{' line ' + d.bid_line if d.bid_line else ''}: {d.submitted} → {d.awarded}"
        rows.append(
            ("Award difference", str(d.diff_no), text, _person(d.owner), d.source, approved)
        )
    return rows


def obligation_open(o: AwardObligation) -> bool:
    due: TrackedDate = getattr(o, "due")  # noqa: B009
    return o.evidence_id is None or due.marker is not Marker.NONE


def obligation_rows(bid: Bid) -> list[Row]:
    rows: list[Row] = []
    for o in AwardObligation.objects.filter(bid=bid).order_by("kind", "created_at"):
        due: TrackedDate = getattr(o, "due")  # noqa: B009
        state = "Open" if obligation_open(o) else "In"
        evidence = f"evidence {o.evidence_id}" if o.evidence_id else "no evidence file"
        rows.append(("Bonds and insurance", o.kind, o.form or "Unknown", "", state,
                     f"due {date_text(due)}; {evidence}"))  # fmt: skip
    return rows


def scope_rows(bid: Bid, version: BidVersion) -> list[Row]:
    rows: list[Row] = []
    for a in ScopeAssignment.objects.filter(bid=bid, version=version).order_by("item_id"):
        detail = f"package {a.package_id or 'Unknown'}; furnish {a.furnish}; install {a.install}"
        rows.append(("Scope", a.item_id, a.basis, a.performer, "", detail))
    for e in Exclusion.objects.filter(bid=bid).order_by("exclusion_id"):
        rows.append(("Exclusion", e.exclusion_id, e.description, e.owner, "", e.reason))
    return rows


def budget(bid: Bid) -> dict[str, list[Tracked]]:
    """T5 direct cost by cost code (blank code = "Unknown"), lines in code order."""
    groups: dict[str, list[Tracked]] = {}
    for line in EstimateLine.objects.filter(bid=bid).order_by("cost_code", "item_id"):
        groups.setdefault(line.cost_code or "Unknown", []).append(tracked(line, "direct_cost"))
    return groups


def budget_rows(by_code: Mapping[str, list[Tracked]]) -> list[Row]:
    """One row per cost code; each figure is total() of its T5 lines (5.1)."""
    return [
        ("Budget (T5)", code, "Direct cost", "", total_text(total(values)), f"{len(values)} lines")
        for code, values in by_code.items()
    ]


def quote_rows(bid: Bid) -> list[Row]:
    rows: list[Row] = []
    for q in QuoteLevel.objects.filter(bid=bid, selected=True).order_by("level_id"):
        detail = f"quote {q.quote_ref or 'Unknown'}; lead time {q.lead_time or 'Unknown'}"
        detail += f"; expires {q.expires or 'Unknown'}"
        rows.append(("Quote carried (T7)", q.level_id, f"{q.work_package} {q.item_id}".strip(),
                     q.bidder, money_text(tracked(q, "leveled_amount")), detail))  # fmt: skip
    return rows


def risk_rows(bid: Bid) -> list[Row]:
    rows: list[Row] = []
    for r in Risk.objects.filter(bid=bid).select_related("owner").order_by("risk_id"):
        value = f"likely {money_text(tracked(r, 'likely'))}; carried "
        value += money_text(tracked(r, "carried"))
        detail = f"treatment {r.treatment or 'Unknown'}; {r.status}"
        rows.append(("Risk (T9)", r.risk_id, r.description, _person(r.owner), value, detail))
    return rows


def deliverable_rows(bid: Bid) -> list[Row]:
    rows: list[Row] = []
    reqs = ComplianceReq.objects.filter(bid=bid, due_phase="Performance").exclude(
        applicability="Inapplicable"
    )
    for q in reqs.select_related("responsible_person").order_by("req_id"):
        who = _person(q.responsible_person) or q.responsible_role
        detail = f"proof {q.proof_required or 'Unknown'}; due {q.due_date or 'Unknown'}"
        rows.append(("Deliverable (T1)", q.req_id, q.obligation, who, q.applicability, detail))
    submittal = apps.get_model("purchasing", "Submittal")
    for s in submittal.objects.filter(bid=bid, is_current=True).order_by("submittal_id"):
        rows.append(("Submittal / CDRL (9.6)", f"{s.submittal_id} rev {s.revision}", s.title,
                     s.supplier, s.deliverable_type, s.status))  # fmt: skip
    return rows


def sov_rows(s: sov.Schedule) -> list[Row]:
    return [
        ("Schedule of values", line, desc, "", value, f"{kind}; {qty} {unit}")
        for line, _item, desc, qty, unit, _price, value, kind in sov.rows(s)
    ]


def pack(user: User, bid: Bid, filters: Mapping[str, str]) -> ReportTable:
    """B7: refused unless the award setup is accepted (AT-RP13)."""
    setup = accepted_setup(bid)
    version = setup.version
    by_code = budget(bid)
    schedule = sov.schedule(bid)
    obligations = AwardObligation.objects.filter(bid=bid)
    still_open = sum(1 for o in obligations if obligation_open(o))
    rows = [
        *contract_rows(setup),
        *difference_rows(bid),
        *obligation_rows(bid),
        *scope_rows(bid, version),
        *budget_rows(by_code),
        *quote_rows(bid),
        *risk_rows(bid),
        *deliverable_rows(bid),
        *sov_rows(schedule),
    ]
    totals = (
        ("Budget, T5 direct cost", total_text(total(v for vs in by_code.values() for v in vs))),
        ("Contract sum (Base lines)", total_text(schedule.contract_sum)),
        ("Option and Alternate lines", total_text(schedule.other)),
        ("Bonds and insurance open", f"{still_open} of {obligations.count()}"),
    )
    return ReportTable(
        KEY,
        "Award handoff pack",
        f"{bid.bid_no} awarded version {version.seq}",
        HEADERS,
        tuple(rows),
        totals,
        notes=(sov.NO_COLUMNS_NOTE,),
    )


register_bid(BidReport(KEY, "Award handoff pack", pack, ()))
