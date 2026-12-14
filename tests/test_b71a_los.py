"""B71a: limitations on subcontracting at bid time (design 7.4f, 4D.5 G-18, 7.14 workshare;
AT-LOS1, AT-TM1 LOS half; SAMPLE data only).

The SAMPLE bid is B54a's `_sample` (B24a estimate, selling price 7500.00; item MP-EST-0001
self-performed in PK-MECH, PK-SUB the sub's package). Quotes are B22's T7 rows.
"""

from __future__ import annotations

import io
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import _item
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b22_quotes import _quote
from test_b26a_workbook import _req
from test_b26c1_raw_data import _rows
from test_b54a_scope import _sample
from test_b70b_teaming import _pct

from app.estimating import acceptance, evaluation, los, rawdata, scope, teaming
from app.estimating.acceptance import Outcome
from app.estimating.grids import GridInputError
from app.estimating.models import (
    Bid,
    ComplianceReq,
    LosCategory,
    LosRecord,
    RegulatoryCheck,
    StepDefinition,
)
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db
SUB = "SAMPLE Mech Supply"  # B22 _quote's bidder
CLAUSE = "SAMPLE FAR 52.219-14 Limitations on Subcontracting (Services)"


def _step6(bid: Bid) -> list[str]:
    """The G-18 reasons that hold step 6 acceptance."""
    result = acceptance.run(bid, StepDefinition.objects.get(number=6))
    return [r for r in result.reasons if r.startswith("G-18: ")]


def _g18(bid: Bid) -> evaluation.CheckLine:
    return next(g for g in evaluation.evaluate(bid).gates if g.check_id == "G-18")


def _held(bid: Bid) -> bool:
    texts = {h.text for h in evaluation.evaluate(bid).hold_reasons}
    return "G-18 Limitations on subcontracting" in texts


def _los_bid(team: Team, no: str) -> Bid:
    """A services bid: T1 row R-LOS (Applicable) names the clause; MP-0001 subcontracted to
    SAMPLE Mech Supply, whose selected quote levels at 3500.00 (3000 + tax 500)."""
    bid = _sample(team, no)
    _req(bid, team, "R-LOS", obligation=CLAUSE, applicability="Applicable",
         reviewer=str(team.lead.pk), review_date="2026-12-01")  # fmt: skip
    _item(bid, team, "MP-0001")
    scope.assign(bid, "MP-0001", "Subcontract", by=team.estimator, package_id="PK-SUB")
    quote_file = _file(bid, "SAMPLE quote LV-001.pdf", team.estimator)
    _quote(bid, team, "LV-001", quote_file.pk, item_id="MP-0001", work_package="PK-SUB",
           original_amount="3000", selected="Y")  # fmt: skip
    return bid


def _evidence(bid: Bid, team: Team, name: str) -> int:
    return int(_file(bid, f"SAMPLE {name}.pdf", team.estimator).pk)


def test_at_los1_limitations_on_subcontracting_at_bid(team: Team) -> None:
    """AT-LOS1 (7.4f, G-18): a services bid whose selected quotes to non-similarly-situated
    subcontractors exceed the recorded cap, or with a performer's status Unknown, cannot accept
    step 6; a cap that is Not verified also holds."""
    plain = _sample(team, "SAMPLE-B71-0")
    assert _step6(plain) == [] and _g18(plain).outcome == Outcome.PASSED.value

    bid = _los_bid(team, "SAMPLE-B71-1")
    assert _step6(bid) == [
        "G-18: T1 row R-LOS names a limitations-on-subcontracting clause: record the LOS "
        "category and cap (7.4f)"
    ]
    assert _g18(bid).outcome == Outcome.NOT_VERIFIED.value and _held(bid)

    los.record_los(bid, by=team.estimator, los_category="Services", req_id="R-LOS")
    check = RegulatoryCheck.objects.get(bid=bid, subject_type=los.SUBJECT)
    assert (check.verified_value, check.applies, check.req_id) == ("0.50", "Not verified", "R-LOS")
    s = los.share(bid)
    assert s.share.value is None and s.cap.marker is Marker.NOT_VERIFIED
    held = _step6(bid)
    assert f"G-18: {SUB}: similarly situated status is Unknown" in held
    cap_note = "G-18: cap 50.00% (Not verified) for Services is Not verified: check it on the bid"
    assert cap_note in held

    # Status No with evidence: share = 3500 / 7500 = 46.67 %, under the cap; the Not verified
    # cap still holds on its own.
    los.record_status(bid, SUB, "No", by=team.estimator, evidence_id=_evidence(bid, team, "SBA"))
    s = los.share(bid)
    assert s.paid.value == Decimal("3500") and s.base.value == Decimal("7500")
    assert s.share.value is not None and s.share.value.quantize(Decimal("0.0001")) == Decimal(
        "0.4667"
    )
    assert _step6(bid) == [
        "G-18: cap 50.00% (Not verified) for Services is Not verified: check it on the bid"
    ]
    los.verify_cap(bid, by=team.lead, cap=Decimal("0.50"), rationale="SAMPLE clause text checked")
    assert _step6(bid) == [] and _g18(bid).outcome == Outcome.PASSED.value and not _held(bid)

    # A second selected quote to a non-similarly-situated sub takes the share over the cap.
    _item(bid, team, "MP-0002")
    scope.assign(bid, "MP-0002", "Service quote", by=team.estimator, package_id="PK-SUB")
    other = _file(bid, "SAMPLE quote LV-002.pdf", team.estimator)
    _quote(bid, team, "LV-002", other.pk, item_id="MP-0002", bidder="SAMPLE Clean Co",
           original_amount="500", tax="Known zero: SAMPLE exempt", selected="Y")  # fmt: skip
    assert "G-18: SAMPLE Clean Co: similarly situated status is Unknown" in _step6(bid)
    los.record_status(bid, "SAMPLE Clean Co", "No", by=team.estimator,
                      evidence_id=_evidence(bid, team, "Clean Co status"))  # fmt: skip
    assert _step6(bid) == ["G-18: share 53.33% is over the cap 50.00%"]
    assert _g18(bid).outcome == Outcome.FAILED.value and _held(bid)

    # A similarly situated subcontractor's amount does not count.
    los.record_status(bid, "SAMPLE Clean Co", "Yes", by=team.estimator,
                      evidence_id=_evidence(bid, team, "Clean Co SBA"))  # fmt: skip
    assert _step6(bid) == [] and not _held(bid)

    # A self-performed item's selected quote is not a subcontract amount (G-12 handles it).
    assert los.share(bid).paid.value == Decimal("3500")

    # Bid Raw Data line (7.9a export, which carries the bid banner).
    book = load_workbook(io.BytesIO(rawdata.export_raw_data(bid, team.estimator.username)))
    line = _rows(book["Bid Header"])["Limitations-on-subcontracting category and cap"]
    assert line[1] == "Services; cap 50.00%; share 46.67%"


def test_at_tm1_workshare_enters_los_share(team: Team) -> None:
    """AT-TM1, the LOS half (7.14 "Workshare feeds the limitations-on-subcontracting share"):
    a teaming partner's workshare enters the share; an NDA's Unknown workshare does not."""
    bid = _los_bid(team, "SAMPLE-B71-2")
    los.record_los(bid, by=team.estimator, los_category="Services", req_id="R-LOS")
    los.verify_cap(bid, by=team.lead, cap=Decimal("0.50"), rationale="SAMPLE clause checked")
    los.record_status(bid, SUB, "No", by=team.estimator, evidence_id=_evidence(bid, team, "SBA"))
    assert _step6(bid) == []

    teaming.record_agreement(bid, by=team.estimator, partner_name="SAMPLE NDA Only Co",
                             partner_role="Subcontractor", agreement_type="NDA")  # fmt: skip
    assert _step6(bid) == []  # an NDA carries no workshare

    teaming.record_agreement(bid, by=team.estimator, partner_name="SAMPLE Teaming Sub",
                             partner_role="Subcontractor", agreement_type="Teaming agreement",
                             workshare=_pct("0.10"))  # fmt: skip
    assert "G-18: SAMPLE Teaming Sub: similarly situated status is Unknown" in _step6(bid)
    los.record_status(bid, "SAMPLE Teaming Sub", "No", by=team.estimator,
                      evidence_id=_evidence(bid, team, "Teaming Sub status"))  # fmt: skip
    s = los.share(bid)
    assert s.paid.value == Decimal("4250")  # 3500 + 0.10 × 7500
    assert _step6(bid) == ["G-18: share 56.67% is over the cap 50.00%"]

    # A Prime partner is not our subcontractor.
    teaming.record_agreement(bid, by=team.estimator, partner_name="SAMPLE Prime Partner",
                             partner_role="Prime", agreement_type="Teaming agreement",
                             workshare=_pct("0.40"))  # fmt: skip
    assert los.share(bid).paid.value == Decimal("4250")


def test_b71a_rules(team: Team) -> None:
    """Refusals, Inapplicable clause, construction base without materials, unseeded cap."""
    bid = _los_bid(team, "SAMPLE-B71-3")
    with pytest.raises(GridInputError):
        los.record_los(bid, by=team.estimator, los_category="Services", req_id="R-NONE")
    with pytest.raises(GridInputError):
        los.record_los(bid, by=team.admin, los_category="Services", req_id="R-LOS")
    with pytest.raises(GridInputError):
        los.verify_cap(bid, by=team.lead, cap=Decimal("0.5"), rationale="SAMPLE")  # no record
    with pytest.raises(GridInputError):  # Yes / No need evidence
        los.record_status(bid, SUB, "No", by=team.estimator)

    # Mixed has no seeded cap: Unknown until entered.
    los.record_los(bid, by=team.estimator, los_category="Mixed", req_id="R-LOS")
    assert los.share(bid).cap.marker is Marker.UNKNOWN
    assert any("cap is Unknown for Mixed" in r for r in _step6(bid))
    with pytest.raises(GridInputError):
        los.verify_cap(bid, by=team.lead, cap=Decimal("1.5"), rationale="SAMPLE")

    # Special trade construction: 75 % suggestion; base = price less T5 material cost.
    los.record_los(bid, by=team.estimator, los_category=LosCategory.SPECIAL_TRADE,
                   req_id="R-LOS")  # fmt: skip
    assert LosRecord.objects.get(bid=bid).cap_check.verified_value == "0.75"
    s = los.share(bid)
    assert s.base.value is not None and s.base.value < Decimal("7500")

    # The clause's T1 row made Inapplicable: G-18 passes.
    row = ComplianceReq.objects.get(bid=bid, req_id="R-LOS")
    row.applicability, row.rationale = "Inapplicable", "SAMPLE not a set-aside"
    row.save()
    assert _step6(bid) == [] and _g18(bid).outcome == Outcome.PASSED.value
    assert "Inapplicable" in los.raw_data_text(bid)
