"""B77: 9.11 purchasing-system criteria map and report pack (AT-P28). The Contracts Lead
enters criteria (none seeded); each is mapped to records, reports or a company policy, or is
a gap with an owner; the report pack lists the purchasing records of a date range.
SAMPLE data only: the criterion texts below are invented placeholders, not the clause."""

import io
from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
from openpyxl import load_workbook
from test_b18a_steps import Team
from test_b20a_estimate import team  # noqa: F401
from test_b52a_award import PKG
from test_b52b_release import today
from test_b53b_closeout import _evidence
from test_b76a_quality import _ncr, _received
from test_b76b_supplier import _close

from app.core.access import grant_designation
from app.core.contracts import Designation
from app.estimating import fascsa, reports
from app.estimating.models import FASCSA_NONE
from app.estimating.reports import ReportRefused
from app.purchasing import consent, systemmap, systempack
from app.purchasing.models import (
    AwardRecord,
    ConsentKind,
    CriterionSupport,
    PackRecord,
    SupportKind,
    SystemCriterion,
)
from app.purchasing.systemmap import GAP, SystemMapRefused

pytestmark = pytest.mark.django_db
NOW = timezone.now()


def _criteria(people: Team) -> tuple[str, str, str]:
    """Three SAMPLE criteria: records and a report; a company policy; a gap."""
    lead = people.coordinator
    grant_designation(people.admin, lead, Designation.CONTRACTS_LEAD)
    made = [
        systemmap.add_criterion(
            lead, text=f"SAMPLE criterion {n}", citation=f"SAMPLE citation (c)({n})",
            baseline="SAMPLE baseline: clause date as the Contracts Lead read it",
        ).criterion_id
        for n in (1, 2, 3)
    ]  # fmt: skip
    one, two, three = made
    systemmap.add_support(lead, one, SupportKind.RECORD, PackRecord.AWARD.value)
    systemmap.add_support(lead, one, SupportKind.RECORD, PackRecord.APPROVAL.value)
    systemmap.add_support(lead, one, SupportKind.REPORT, "PS2")
    systemmap.add_support(
        lead, two, SupportKind.POLICY, "SAMPLE purchasing manual", reference="SAMPLE QM-7 rev B"
    )
    return one, two, three


def test_at_p28_purchasing_system_report(team: Team) -> None:  # noqa: F811
    """AT-P28: every criterion entered is mapped to a record, report or policy or listed as a
    gap; the report pack lists the records for the date range."""
    assert not SystemCriterion.objects.exists()  # 9.11: nothing seeded
    one, two, three = _criteria(team)
    states = {s.criterion.criterion_id: s for s in systemmap.criteria_map()}
    assert (one, two, three) == ("PSC-0001", "PSC-0002", "PSC-0003")
    assert states[one].supports == (
        "BidSuite record: Award record",
        "BidSuite record: Approval within authority",
        "BidSuite report: PS2 Purchasing-system report pack",
    )
    assert states[two].supports == ("Company policy: SAMPLE purchasing manual (SAMPLE QM-7 rev B)",)
    assert [c for c, s in states.items() if s.gap] == [three]

    table = reports.build(team.manager, "PS1", {}, NOW)
    rows = {r[0]: r for r in table.rows}
    assert rows[three][4:] == (GAP, team.coordinator.get_username())  # gap with its owner
    assert rows[one][5] == "" and rows[two][4].startswith("Company policy")
    assert rows[one][2] == "SAMPLE citation (c)(1) (Not verified)"
    totals = dict(table.totals)
    assert (totals["Criteria"], totals["Gaps"]) == ("3", "1")
    assert totals["Review figure (expected Government sales)"] == "50000000 (Not verified)"
    assert totals["Company's expected sales, next 12 months"] == "Unknown"

    # the pack: a released package with its records, an NCR, a rating, FASCSA and consent
    bid, by, item, receipt = _received(team, "SAMPLE-B77-PACK")
    _ncr(bid, team, by, item, receipt)
    _close(bid, team, by, item)
    fascsa.record_search(bid, by=team.manager, searched_on=today(), result=FASCSA_NONE)
    consent.set_requirement(bid.bid_id, PKG, by=by, required=True, kind=ConsentKind.CONSENT,
                            basis="SAMPLE subcontracts clause")  # fmt: skip
    consent.attach_letter(bid.bid_id, PKG, by=by, obtained_on=today(),
                          evidence_file_id=_evidence(bid, team, "SAMPLE-consent.pdf"))  # fmt: skip

    period = {"from": str(today() - timedelta(days=3)), "to": str(today())}
    pack = reports.build(team.manager, "PS2", period, NOW)
    kinds = [r[0] for r in pack.rows if r[1] == bid.bid_no]
    expected = [k.value for k in PackRecord if k is not PackRecord.SOLE_SOURCE]
    assert sorted(set(kinds), key=[k.value for k in PackRecord].index) == expected
    assert kinds == sorted(kinds, key=[k.value for k in PackRecord].index)  # pack order
    by_kind = {r[0]: r for r in pack.rows if r[1] == bid.bid_no}
    award = by_kind[PackRecord.AWARD.value]
    assert "price reasonableness: Competition" in award[6] and award[7] == "Approved"
    assert "Approved by" in by_kind[PackRecord.APPROVAL.value][6]
    assert by_kind[PackRecord.FLOWDOWN.value][7] == "SAMPLE-ACCEPTANCE-1"
    assert by_kind[PackRecord.SAM.value][4] == str(today() - timedelta(days=2))
    assert by_kind[PackRecord.NCR.value][3] == "NCR-0001"
    assert kinds.count(PackRecord.CONSENT.value) == 2  # requirement, then the letter
    assert dict(pack.totals)["Records"] == str(len(pack.rows))
    assert bid in pack.bids

    earlier = {"from": str(today() - timedelta(days=30)), "to": str(today() - timedelta(days=3))}
    assert not [r for r in reports.build(team.manager, "PS2", earlier, NOW).rows
                if r[1] == bid.bid_no]  # fmt: skip
    sam_only = {"from": str(today() - timedelta(days=2)), "to": str(today() - timedelta(days=2))}
    assert [r[0] for r in reports.build(team.manager, "PS2", sam_only, NOW).rows
            if r[1] == bid.bid_no] == [PackRecord.SAM.value]  # fmt: skip

    _run, data, name = reports.run(team.manager, "PS2", "xlsx", period)
    assert name.startswith("PS2_")
    sheet = load_workbook(io.BytesIO(data)).worksheets[0]
    assert [c.value for c in sheet[1]][:4] == ["Record", "Bid", "Package", "Record ID"]


def test_b77_sole_source_and_pack_refusals(team: Team) -> None:  # noqa: F811
    bid, by, _item, _receipt = _received(team, "SAMPLE-B77-SOLE")
    AwardRecord.objects.filter(bid=bid, package_id=PKG).update(
        basis="Sole source", sole_source_justification="SAMPLE only qualified source"
    )
    rows = systempack.pack_rows([bid], today(), today())
    sole = [r for r in rows if r[0] == PackRecord.SOLE_SOURCE.value]
    assert [r[6] for r in sole] == ["SAMPLE only qualified source"]
    with pytest.raises(ReportRefused, match="on or after From"):
        reports.build(team.manager, "PS2", {"from": str(today()), "to": "2000-01-01"}, NOW)
    with pytest.raises(ReportRefused, match="Bid Manager"):
        reports.build(team.estimator, "PS2", {"from": str(today()), "to": str(today())}, NOW)


def test_b77_criteria_refusals(team: Team) -> None:  # noqa: F811
    with pytest.raises(SystemMapRefused, match="only a Contracts Lead"):
        systemmap.add_criterion(team.manager, text="SAMPLE", citation="SAMPLE", baseline="S")
    one, _two, three = _criteria(team)
    lead = team.coordinator
    with pytest.raises(SystemMapRefused, match="citation and baseline"):
        systemmap.add_criterion(lead, text="SAMPLE", citation=" ", baseline="")
    with pytest.raises(SystemMapRefused, match="a BidSuite record is one of"):
        systemmap.add_support(lead, three, SupportKind.RECORD, "SAMPLE invented record")
    with pytest.raises(SystemMapRefused, match="not a BidSuite report"):
        systemmap.add_support(lead, three, SupportKind.REPORT, "ZZ9")
    with pytest.raises(SystemMapRefused, match="where the company policy is kept"):
        systemmap.add_support(lead, three, SupportKind.POLICY, "SAMPLE policy")
    with pytest.raises(SystemMapRefused, match="already mapped"):
        systemmap.add_support(lead, one, SupportKind.REPORT, "PS2")
    with pytest.raises(SystemMapRefused, match="not a purchasing-system criterion"):
        systemmap.add_support(lead, "PSC-9999", SupportKind.REPORT, "PS1")
    with pytest.raises(SystemMapRefused, match="only a Contracts Lead"):
        systemmap.add_support(team.manager, three, SupportKind.REPORT, "PS1")

    systemmap.set_owner(lead, three, team.manager)
    gap = [s for s in systemmap.criteria_map() if s.gap]
    assert [(s.criterion.criterion_id, s.criterion.owner) for s in gap] == [(three, team.manager)]
    systemmap.add_support(lead, three, SupportKind.REPORT, "A5")
    assert not [s for s in systemmap.criteria_map() if s.gap]

    with pytest.raises(IntegrityError), transaction.atomic():  # the database checks too
        CriterionSupport.objects.create(
            support_id="PSS-9999", criterion_id=three, kind=SupportKind.POLICY.value,
            target="SAMPLE", created_by=lead,
        )  # fmt: skip
