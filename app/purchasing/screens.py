"""The 9.4 compliance screens chosen from the bid type (9.1, 9.4, 4D.4 A; AT-A2; B42b).

screens(bid_id) lists every 9.4 screen for a bid whose Purchasing has started, in 9.4 order.
The choice uses the bid type recorded on the Purchasing workbook at start (9.1: "The clause
screens (9.4) and flowdown seeds are chosen from the bid's bid type (4D.4 A),
funding_source and contract type"). A screen the bid type rules out reads
"Not applicable – <reason>" (9.1: federal-only screens on Commercial and State and local
bids). A screen that applies reads "Not verified – <reason>": 9.4 "Every clause number,
threshold or day count is Not verified until a user checks it on Acquisition.gov, SAM.gov
or eCFR and records the check". No clause number or threshold is seeded here.

TODO(design): 9.1/9.4 do not list which screens are federal-only. Built (recommended):
federal-only (Federal and Defense) = domestic content, prohibited sources, cybersecurity and
CMMC, Davis-Bacon, subcontracting plan and eSRS, prompt payment, Miller Act, counterfeit
parts, FASCSA; defense-only = specialty metals; every bid type = retainage, export control.
Davis-Bacon and domestic content also apply to a State and local bid whose funding_source is
FederallyAssisted (4D.4 A: "the federal requirements its funding brings ... are still
screened ... from funding_source").
TODO(design): 4D.4 A "a requirement recorded in T1 applies whatever the bid type": matching
T1 rows to screens needs clause data (PUR-02, B46), never free text; not built here. The
contract type (9.1) has no field yet. Recording a screen's clause, version, rationale,
evidence and reviewer (9.4) is the regulatory_check / Flowdowns work of a later block.
"""

import uuid
from dataclasses import dataclass

from app.estimating.contracts import BidType, FundingSource
from app.estimating.models import BidRouting
from app.purchasing.contracts import PurchasingStartRefused
from app.purchasing.models import PurchasingWorkbook

FEDERAL = frozenset({BidType.FEDERAL, BidType.DEFENSE})
DEFENSE = frozenset({BidType.DEFENSE})
EVERY = frozenset(BidType)
ASSISTED = "assisted"  # also applies on a federally assisted State and local bid

# (name, bid types it applies to, extra rule) in 9.4 order.
SCREENS: tuple[tuple[str, frozenset[BidType], str], ...] = (
    ("Domestic content (Buy American, BABA, TAA)", FEDERAL, ASSISTED),
    ("Prohibited sources (FAR Section 889, DFARS restrictions)", FEDERAL, ""),
    ("Cybersecurity flowdown and recipient CMMC status", FEDERAL, ""),
    ("Davis-Bacon for site work", FEDERAL, ASSISTED),
    ("Small-business subcontracting plan and eSRS reporting", FEDERAL, ""),
    ("Prompt payment", FEDERAL, ""),
    ("Retainage", EVERY, ""),
    ("Miller Act", FEDERAL, ""),
    ("Specialty-metals restrictions", DEFENSE, ""),
    ("Counterfeit and suspect-counterfeit electronic parts", FEDERAL, ""),
    ("Export control (ITAR or EAR)", EVERY, ""),
    ("FASCSA orders (supply-chain)", FEDERAL, ""),
)
CHECK = (
    "Not verified – applies only when the contract's clauses call for it; check the clause "
    "on Acquisition.gov, SAM.gov or eCFR and record the check (9.4)"
)


@dataclass(frozen=True)
class Screen:
    """One 9.4 screen on this bid: applies, and the status wording shown (11.2a)."""

    name: str
    applies: bool
    status: str


def _screen(name: str, scope: frozenset[BidType], rule: str, bid_type: BidType,
            funding: str) -> Screen:  # fmt: skip
    if bid_type in scope:
        return Screen(name, True, CHECK)
    if rule == ASSISTED and funding == FundingSource.FEDERALLY_ASSISTED.value:
        return Screen(
            name,
            True,
            "Not verified – federally assisted funding brings federal "
            "requirements (4D.4 A); check the contract's clauses and record the check",
        )
    kind = "defense-only (DFARS)" if scope == DEFENSE else "federal-only"
    why = f"a {kind} screen; this bid's bid type is {bid_type.label()}"
    return Screen(name, False, f"Not applicable – {why}")


def screens(bid_id: uuid.UUID) -> list[Screen]:
    """The bid's 9.4 screens, chosen from the bid type recorded when Purchasing started."""
    workbook = PurchasingWorkbook.objects.filter(bid_id=bid_id).first()
    if workbook is None:
        raise PurchasingStartRefused("Purchasing has not been started on this bid")
    routing = BidRouting.objects.filter(bid_id=bid_id).first()
    funding = routing.funding_source if routing is not None else ""
    bid_type = BidType(workbook.bid_type)
    return [_screen(name, scope, rule, bid_type, funding) for name, scope, rule in SCREENS]
