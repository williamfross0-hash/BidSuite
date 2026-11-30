"""T8 RFI log and T1 compliance matrix grids (design 7.4c T8 and T1; block B19b).

Registered on the B19a grid engine (app/estimating/grids.py) at start-up (apps.py). Word
headers are copied verbatim in Word order (Appendix B Q24). T8 comes first: T1's Linked
RFI ID refers to it.

TODO(design): 7.4c gives no RFI ID or Req ID format: typed once, unique per bid, never
changed (as B19a). Status is free text (7.4c "text").
TODO(design): T1/T8 money (Cost Impact, Impact on Price) is "Tracked money; Unknown, never
0": blank = Unknown; 0 is refused (Known zero needs a reason the grid does not ask for);
negative amounts are accepted (7.4c is silent on credits).
TODO(design): T1 Responsible Role "text (designation)": one of the 4A designations.
TODO(design): T1 Information Category "feeds the 5.5 data gate": stored here; the data
gate does not read it yet. T8 Impact on Quantity "Tracked quantity optional": text only.
TODO(design): T8 "the takeoff export writes those five in that order": the takeoff block's.
"""

from datetime import date
from typing import Any

from app.core.contracts import Designation
from app.estimating.grids import Column, Grid, register
from app.estimating.models import (
    APPLICABILITY,
    DESTINATIONS,
    DUE_PHASES,
    MARKINGS,
    RFI_ORIGINS,
    Bid,
    ComplianceReq,
    ComplianceReqItem,
    Document,
    Rfi,
    RfiItem,
)

DESIGNATIONS = tuple(d.value for d in Designation)


def compliance_rules(values: dict[str, Any]) -> dict[str, str]:
    """The Word T1 rules: nothing is set to Applicable or Inapplicable without a reviewer
    and review date; Inapplicable needs a rationale; a due date needs a time zone."""
    errors: dict[str, str] = {}
    applicability = values.get("applicability")
    if applicability != "Not verified":
        if values.get("reviewer") is None:
            errors["reviewer"] = f"required when Applicability is {applicability}"
        if not isinstance(values.get("review_date"), date):
            errors["review_date"] = f"required when Applicability is {applicability}"
    if applicability == "Inapplicable" and not values.get("rationale"):
        errors["rationale"] = "required when Applicability is Inapplicable"
    if values.get("due_date") is not None and not values.get("due_tz"):
        errors["due_tz"] = "required when a due date is set"
    return errors


def load() -> None:
    """Called by apps.py; the two grids are registered when this module is imported."""


def _compliance_initial(bid: Bid) -> dict[str, str]:
    return {
        "applicability": "Not verified",
        "business_unit": str(bid.business_unit_id),
        "due_tz": bid.due_tz,
    }


register(
    Grid(
        key="rfi",
        template="T8",
        title="RFI log",
        model=Rfi,
        initial=lambda bid: {"origin": "Estimating"},
        columns=(
            Column("rfi_id", "RFI ID", required=True),
            Column("origin", "Origin (Estimating/Takeoff)", "choice", RFI_ORIGINS, required=True),
            Column("source_rfi_id", "Source RFI ID"),
            Column("doc_id", "Doc ID", "ref", target=Document, target_id="doc_id"),
            Column("location", "Sheet/Detail/Section"),
            Column("question", "Question", required=True),
            Column("conflict_between", "Conflict Between"),
            Column("item_links", "Affected Item IDs", "items", target=RfiItem),
            Column("impact_quantity", "Impact on Quantity"),
            Column("impact_price", "Impact on Price", "money"),
            Column("suggested_resolution", "Suggested Resolution"),
            Column("owner", "Owner", "person"),
            Column("date_submitted", "Date Submitted", "date"),
            Column("channel", "Channel"),
            Column("response", "Response"),
            Column("response_date", "Response Date", "date"),
            Column(
                "addendum_ref", "Addendum/SF 30 Ref", "ref", target=Document, target_id="doc_id"
            ),
            Column("status", "Status"),
        ),
    )
)

register(
    Grid(
        key="compliance",
        template="T1",
        title="Compliance matrix",
        model=ComplianceReq,
        initial=_compliance_initial,
        check=compliance_rules,
        columns=(
            Column("req_id", "Req ID", required=True),
            Column("business_unit", "Business Unit (from company settings)", "unit"),
            Column("source_doc_id", "Source Doc ID", "ref", target=Document, target_id="doc_id"),
            Column("section_page_clause", "Section/Page/Clause"),
            Column("drawing_sheet", "Drawing/Sheet"),
            Column("addendum_ref", "Addendum or SF 30 No."),
            Column("effective_rev", "Effective Revision"),
            Column("obligation", "Obligation Text", required=True),
            Column(
                "due_phase",
                "Due Phase (With Offer/Before Award/Performance)",
                "choice",
                DUE_PHASES,
            ),
            Column(
                "applicability",
                "Applicability (Applicable/Inapplicable/Not verified)",
                "choice",
                APPLICABILITY,
                required=True,
            ),
            Column("rationale", "Applicability Rationale"),
            Column(
                "information_category",
                "Information Category (None/FCI/CUI/Export-controlled)",
                "choice",
                MARKINGS,
            ),
            Column("responsible_role", "Responsible Role", "choice", DESIGNATIONS),
            Column("responsible_person", "Responsible Person", "person"),
            Column("due_date", "Due Date", "date"),
            Column("due_time", "Due Time", "time"),
            Column("due_tz", "Time Zone", "tz"),
            Column("proof_required", "Proof Required"),
            Column("cost_impact", "Cost Impact", "money"),
            Column("schedule_impact", "Schedule Impact"),
            Column(
                "destination",
                "Bid Destination (Form/Volume/Estimate Line)",
                "choice",
                DESTINATIONS,
            ),
            Column("rfi_id", "Linked RFI ID", "ref", target=Rfi, target_id="rfi_id"),
            Column("item_links", "Linked Item IDs", "items", target=ComplianceReqItem),
            Column("status", "Status"),
            Column("reviewer", "Reviewer", "person"),
            Column("review_date", "Review Date", "date"),
        ),
    )
)
