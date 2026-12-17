"""B52b: the 9.8 release checklist (checks 1 to 15, seeded per package) and gate G-15.

Done when (B52b part of Step 67 B52): AT-P13 (test_at_p13_release_checklist), AT-P14
(test_at_p14_qualification_expiry), AT-P15 (test_at_p15_award_record), AT-P17
(test_at_p17_sam_recheck) and AT-P18 (test_at_p18_cui_subcontract) pass; AT-P16 (B52a) still
passes. SAMPLE data only.
"""

from datetime import date, timedelta

import pytest
from django.utils import timezone
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import team  # noqa: F401
from test_b52a_award import PKG, _day, _package

from app.core import timing
from app.core.models import TimingKey
from app.estimating.models import Bid, BidCategory
from app.purchasing.awardrecord import approve, prepare
from app.purchasing.contracts import FlowdownApplies, RecipientType
from app.purchasing.flowdowns import add_flowdown, set_applies
from app.purchasing.models import (
    AwardBasis,
    CheckMark,
    PoPackage,
    PoReleaseCheck,
    PriceMethod,
    QualificationKind,
)
from app.purchasing.qualification import add_qualification, need, suppliers
from app.purchasing.release import ReleaseRefused, gate, set_ready
from app.purchasing.releasechecks import (
    NOT_BUILT,
    ReleaseCheckRefused,
    Result,
    checklist,
    mark,
    record_cmmc,
)
from app.purchasing.vendors import record_sam_check
from app.rules.categories import InformationCategory
from app.rules.status import PoStatus

pytestmark = pytest.mark.django_db


def today() -> date:
    """The date now, read per call (a run may cross midnight UTC)."""
    return timezone.localdate()


def _window(people: Team, days: str = "30") -> None:
    if timing.check3_setting(today()) == timing.SETTING_MISSING:
        timing.save_setting(people.admin, TimingKey.SAM_RECHECK, days, "SAMPLE window")


def _vendor(bid: Bid) -> str:
    vendor_id = suppliers(bid.bid_id, PKG)[0][1]
    assert vendor_id is not None
    return vendor_id


def _ready_package(people: Team, no: str) -> tuple[Bid, str, str]:
    """A SAMPLE package whose every check passes or is Not applicable except check 5, which
    holds one flowdown with no recipient acceptance evidence; returns (bid, buyer, FLD id)."""
    bid, _item, by = _package(people, no)
    _window(people)
    vendor = _vendor(bid)
    record_sam_check(bid.bid_id, vendor, registration="Active", exclusion="None",
                     checked=today() - timedelta(days=2), by=by)  # fmt: skip
    prepare(bid.bid_id, PKG, by=by, basis=AwardBasis.LOWEST, price_method=PriceMethod.COMPETITION)
    approve(bid.bid_id, PKG, by=str(people.pricing.pk))
    need(bid.bid_id, PKG, QualificationKind.INSURANCE, by=by, basis="Company setting: SAMPLE")
    cert = _file(bid, "SAMPLE-COI.pdf", people.estimator)
    add_qualification(bid.bid_id, vendor, QualificationKind.INSURANCE, by=by,
                      issued=_day(today() - timedelta(days=30)),
                      expires=_day(today() + timedelta(days=300)),
                      evidence_file_id=str(cert.file_id), checked=True)  # fmt: skip
    fld = add_flowdown(bid.bid_id, PKG, "SAMPLE-CLAUSE-1", by=by,
                       recipient_type=RecipientType.SUBCONTRACTOR)  # fmt: skip
    set_applies(bid.bid_id, fld.flowdown_id, FlowdownApplies.YES, by=by,
                rationale="SAMPLE: applies to the sub")  # fmt: skip
    bond = _file(bid, "SAMPLE-BOND.pdf", people.estimator)
    marks = [
        (1, CheckMark.CONFIRMED, by, None),
        (8, CheckMark.CONFIRMED, str(people.pricing.pk), None),
        (9, CheckMark.CONFIRMED, by, str(bond.file_id)),
        (10, CheckMark.NOT_APPLICABLE, by, None),
        (12, CheckMark.NOT_APPLICABLE, by, None),
        (14, CheckMark.NOT_APPLICABLE, by, None),
        (15, CheckMark.NOT_APPLICABLE, by, None),
    ]
    for no_, how, who, evidence in marks:
        mark(bid.bid_id, PKG, no_, how, by=who, reason="SAMPLE reason", evidence_file_id=evidence)
    return bid, by, fld.flowdown_id


def _row(bid: Bid, no: int) -> tuple[Result, tuple[str, ...]]:
    row = checklist(bid.bid_id, PKG, today())[no - 1]
    return row.result, row.reasons


def test_at_p13_release_checklist(team: Team) -> None:  # noqa: F811
    bid, by, fld = _ready_package(team, "SAMPLE-B52B-P13")
    assert PoReleaseCheck.objects.filter(bid=bid, package_id=PKG).count() == 15  # seeded
    results = {r.check_no: r.result for r in checklist(bid.bid_id, PKG, today())}
    assert results[5] is Result.FAIL and results[6] is Result.NOT_APPLICABLE  # no CUI/FCI
    assert all(r is not Result.FAIL for n, r in results.items() if n != 5)
    assert gate(bid.bid_id, PKG, today()) == [
        f"Check 5 Flowdowns listed, with recipient acceptance evidence: Fail "
        f"({fld} SAMPLE-CLAUSE-1: no recipient acceptance evidence)"
    ]

    with pytest.raises(ReleaseRefused, match="gate G-15") as refused:
        set_ready(bid.bid_id, PKG, by=by, today=today())  # one failed check
    assert refused.value.checks == gate(bid.bid_id, PKG, today())
    assert PoPackage.objects.get(bid=bid, package_id=PKG).status == PoStatus.HOLD.value
    with pytest.raises(ReleaseCheckRefused, match="check 5 fails"):
        mark(bid.bid_id, PKG, 5, CheckMark.NOT_APPLICABLE, by=by, reason="SAMPLE")

    set_applies(bid.bid_id, fld, FlowdownApplies.YES, by=by, rationale="SAMPLE: applies",
                acceptance_evidence="SAMPLE-ACCEPTANCE-1")  # fmt: skip
    assert gate(bid.bid_id, PKG, today()) == []
    assert set_ready(bid.bid_id, PKG, by=by, today=today()).status == PoStatus.READY.value


def test_b52b_marks_are_guarded(team: Team) -> None:  # noqa: F811
    bid, _item, by = _package(team, "SAMPLE-B52B-MK")
    assert _row(bid, 9) == (Result.NOT_VERIFIED, (NOT_BUILT,))  # 12 is a record since B75a
    with pytest.raises(ReleaseCheckRefused, match="applies to every package"):
        mark(bid.bid_id, PKG, 2, CheckMark.NOT_APPLICABLE, by=by, reason="SAMPLE")
    with pytest.raises(ReleaseCheckRefused, match="passes only from its records"):
        mark(bid.bid_id, PKG, 4, CheckMark.CONFIRMED, by=by, reason="SAMPLE")
    with pytest.raises(ReleaseCheckRefused, match="confirmed by a Pricing Approver"):
        mark(bid.bid_id, PKG, 8, CheckMark.CONFIRMED, by=by, reason="SAMPLE")
    with pytest.raises(ReleaseCheckRefused, match="confirmed with its evidence file"):
        mark(bid.bid_id, PKG, 9, CheckMark.CONFIRMED, by=by, reason="SAMPLE")
    with pytest.raises(ReleaseCheckRefused, match="passes only from its records"):
        mark(bid.bid_id, PKG, 12, CheckMark.CONFIRMED, by=by, reason="SAMPLE")
    with pytest.raises(ReleaseCheckRefused, match="give the reason"):
        mark(bid.bid_id, PKG, 15, CheckMark.NOT_APPLICABLE, by=by, reason=" ")
    mark(bid.bid_id, PKG, 15, CheckMark.NOT_APPLICABLE, by=by, reason="SAMPLE: no FASCSA clause")
    assert _row(bid, 15) == (Result.NOT_APPLICABLE, ("Not applicable: SAMPLE: no FASCSA clause",))


def test_at_p14_qualification_expiry(team: Team) -> None:  # noqa: F811
    bid, _item, by = _package(team, "SAMPLE-B52B-P14")
    assert _row(bid, 4)[0] is Result.NOT_VERIFIED  # nothing needed yet
    need(bid.bid_id, PKG, QualificationKind.INSURANCE, by=by, basis="Company setting: SAMPLE")
    cert = _file(bid, "SAMPLE-COI.pdf", team.estimator)
    add_qualification(bid.bid_id, _vendor(bid), QualificationKind.INSURANCE, by=by,
                      issued=_day(today() - timedelta(days=400)),
                      expires=_day(today() - timedelta(days=1)),
                      evidence_file_id=str(cert.file_id), checked=True)  # fmt: skip
    result, reasons = _row(bid, 4)
    assert result is Result.FAIL
    assert reasons == (f"SAMPLE Mech Sub LLC: Insurance certificate or endorsement Expired "
                       f"(expired {(today() - timedelta(days=1)).isoformat()})",)  # fmt: skip
    assert any(f.startswith("Check 4 ") for f in gate(bid.bid_id, PKG, today()))


def test_at_p15_award_record(team: Team) -> None:  # noqa: F811
    bid, _item, by = _package(team, "SAMPLE-B52B-P15", quotes=1)
    assert _row(bid, 2) == (Result.FAIL, ("no award record",))
    prepare(bid.bid_id, PKG, by=by, basis=AwardBasis.LOWEST, price_method=PriceMethod.COMPETITION)
    assert _row(bid, 2) == (Result.FAIL, (
        "1 valid quote(s), 3 expected, and no sole-source justification",
        "award record not approved"))  # fmt: skip
    assert _row(bid, 11) == (Result.FAIL, ("award record not approved",))
    prepare(bid.bid_id, PKG, by=by, basis=AwardBasis.SOLE_SOURCE,
            price_method=PriceMethod.ESTIMATE,
            sole_source_justification="SAMPLE: one licensed sub")  # fmt: skip
    approve(bid.bid_id, PKG, by=str(team.pricing.pk))
    assert _row(bid, 2) == (Result.PASS, ())
    assert _row(bid, 11) == (Result.PASS, ())


def test_at_p17_sam_recheck(team: Team) -> None:  # noqa: F811
    bid, _item, by = _package(team, "SAMPLE-B52B-P17")
    if timing.check3_setting(today()) == timing.SETTING_MISSING:  # AT-P26: listed, not silent
        assert _row(bid, 3) == (Result.FAIL, ("company setting missing",))
        with pytest.raises(ReleaseCheckRefused, match="applies to every package"):
            mark(bid.bid_id, PKG, 3, CheckMark.NOT_APPLICABLE, by=by, reason="SAMPLE")
    _window(team, "30")
    window = timing.check3_setting(today())
    assert isinstance(window, int)
    vendor = _vendor(bid)
    assert _row(bid, 3) == (Result.FAIL, ("SAMPLE Mech Sub LLC: SAM.gov exclusion not checked",))
    old = today() - timedelta(days=window + 1)
    record_sam_check(bid.bid_id, vendor, registration="Active", exclusion="None",
                     checked=old, by=by)  # fmt: skip
    assert _row(bid, 3) == (Result.FAIL, (
        f"SAMPLE Mech Sub LLC: SAM.gov checked {old.isoformat()}, older than the "
        f"{window}-day re-check window",))  # fmt: skip
    record_sam_check(bid.bid_id, vendor, registration="Active", exclusion="None",
                     checked=today(), by=by)  # fmt: skip
    assert _row(bid, 3) == (Result.PASS, ())
    record_sam_check(bid.bid_id, vendor, registration="Active", exclusion="Excluded",
                     checked=today(), by=by)  # fmt: skip
    assert _row(bid, 3) == (Result.FAIL, ("SAMPLE Mech Sub LLC: excluded in SAM.gov",))


def test_at_p18_cui_subcontract(team: Team) -> None:  # noqa: F811
    bid, _item, by = _package(team, "SAMPLE-B52B-P18")
    assert _row(bid, 6) == (Result.NOT_APPLICABLE, ("the bid holds no CUI or FCI",))
    BidCategory.objects.create(bid=bid, category=InformationCategory.CUI.value,
                               created_by=team.estimator)  # fmt: skip
    assert _row(bid, 6) == (Result.FAIL, (
        "SAMPLE Mech Sub LLC: no recorded CMMC status and assessment evidence",))  # fmt: skip
    assert any(f.startswith("Check 6 ") for f in gate(bid.bid_id, PKG, today()))
    with pytest.raises(ReleaseCheckRefused, match="current file of this bid"):
        record_cmmc(bid.bid_id, _vendor(bid), "SAMPLE Level 2 (C3PAO)", by=by,
                    evidence_file_id="999999")  # fmt: skip
    evidence = _file(bid, "SAMPLE-CMMC.pdf", team.estimator)
    rec = record_cmmc(bid.bid_id, _vendor(bid), "SAMPLE Level 2 (C3PAO)", by=by,
                      evidence_file_id=str(evidence.file_id))  # fmt: skip
    assert rec.cmmc_id == "CMM-0001"
    assert _row(bid, 6) == (Result.PASS, ())

    PoPackage.objects.filter(bid=bid, package_id=PKG).update(kind="PO")
    assert _row(bid, 6) == (Result.NOT_APPLICABLE, ("a PO, not a subcontract (9.4)",))
    with pytest.raises(ReleaseCheckRefused, match="not a package"):
        checklist(bid.bid_id, "PO-NONE", today())
