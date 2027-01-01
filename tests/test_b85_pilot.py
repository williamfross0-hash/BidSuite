"""B85: pilot preparation for AT-UI4 and the 11.3 traceability check (design 11.3, 11.4
Phase 7, 12.4 B85). SAMPLE data only.

AT-UI4 itself is run by people at the pilot (tests/pilot/AT-UI4_pilot_checklist.md) and
stays Not verified until the Bid Manager accepts its result. These tests check what can be
checked before it: each of the five pilot cases starts on a fresh install with the bid type
the checklist names, and every 11.3 test ID has a named test except the ones still open.
"""

import re
from dataclasses import replace
from pathlib import Path

import pytest
from test_b17c1_parties import _start
from test_b18a_steps import Team
from test_b85_workflows import _members
from test_b85_workflows import team as team

from app.estimating.bids import start_service_quote
from app.estimating.contracts import BidRole, BidType, FundingSource, RoutingAnswers
from app.estimating.models import Bid
from app.estimating.parties import start_parties
from app.servicequote import lines
from app.servicequote.contracts import QuoteIntake, QuoteStrategy

ROOT = Path(__file__).resolve().parent.parent
CHECKLIST = ROOT / "tests" / "pilot" / "AT-UI4_pilot_checklist.md"
SECTIONS = ROOT / "docs" / "design" / "sections"

# (bid number, funding source, DoD buyer, DFARS clauses, bid type, service quote)
PILOT_CASES = (
    ("PILOT-SAMPLE-COM", FundingSource.PRIVATE, False, False, BidType.COMMERCIAL, False),
    ("PILOT-SAMPLE-STL", FundingSource.STATE_LOCAL, False, False, BidType.STATE_LOCAL, False),
    ("PILOT-SAMPLE-FED", FundingSource.DIRECT_FEDERAL, False, False, BidType.FEDERAL, False),
    ("PILOT-SAMPLE-DEF", FundingSource.DIRECT_FEDERAL, True, True, BidType.DEFENSE, False),
    ("PILOT-SAMPLE-SVC", FundingSource.PRIVATE, False, False, BidType.COMMERCIAL, True),
)

# 11.3 IDs with no named test yet, and why (BLOCKNOTES B85). Shrink this as they are built.
KNOWN_OPEN = {
    "AT-SC8": "needs the WT-1 to WT-3 fixtures (Appendix A); not built",
    "AT-UI4": "run by people at the pilot (tests/pilot/AT-UI4_pilot_checklist.md)",
    # Design revision 31 (8.9, 2026-12-29): each ID leaves this list in the block that builds it.
    **{f"AT-T{n}": "design 8.9: its block is not built yet" for n in (45,)},
    # 7.15 (2027-01-01): blocks CS2 to CS4.
    **{f"AT-CS{n}": "design 7.15: its block is not built yet" for n in (2, 3, 4, 5)},
}


@pytest.mark.django_db
def test_b85_pilot_cases_start(team: Team) -> None:
    """Each AT-UI4 pilot case starts with its SAMPLE start data and gets its bid type."""
    text = CHECKLIST.read_text(encoding="utf-8")
    by = str(team.estimator.pk)
    for bid_no, funding, dod, dfars, bid_type, service in PILOT_CASES:
        routing = RoutingAnswers(funding, defense_buyer=dod, dfars_clauses=dfars)
        start = replace(_start(team, BidRole.PRIME, bid_no), team=_members(team), routing=routing)
        if service:
            bid_id = start_service_quote(start, by=by)
            intake = QuoteIntake("SAMPLE Customer", "SAMPLE-RFQ-PILOT", "SAMPLE net 30",
                                 QuoteStrategy.LUMP_SUM)  # fmt: skip
            lines.open_quote(bid_id, intake, by=team.estimator)
            assert lines.quote_of(Bid.objects.get(bid_id=bid_id)).customer == "SAMPLE Customer"
        else:
            bid_id = start_parties(start, by=by)
        assert Bid.objects.get(bid_id=bid_id).bid_type == bid_type.value, bid_no
        assert f"| {bid_no} | " in text and bid_type.label() in text, bid_no


def _design_ids() -> list[str]:
    found: list[str] = []
    for page in sorted(SECTIONS.glob("11.3_AT-*.md")):
        for line in page.read_text(encoding="utf-8").splitlines():
            match = re.match(r"\|\s*(AT-[A-Z]+\d+[a-z]?)\b", line)
            if match and match.group(1) not in found:
                found.append(match.group(1))
    return found


def test_b85_every_11_3_test_has_a_named_test() -> None:
    """CLAUDE.md 7: each 11.3 ID is one named test (test_at_<id>...), except KNOWN_OPEN."""
    names: set[str] = set()
    for source in (ROOT / "tests").rglob("*.py"):
        names |= set(re.findall(r"def (test_at_[a-z]+\d+[a-z]?)", source.read_text("utf-8")))
    ids = _design_ids()
    assert len(ids) > 200  # the 11.3 tables were read
    missing = {
        i
        for i in ids
        if not any(n == f"test_at_{i[3:].lower()}" or n.startswith(f"test_at_{i[3:].lower()}_")
                   for n in names)
    }  # fmt: skip
    assert missing == set(KNOWN_OPEN)
