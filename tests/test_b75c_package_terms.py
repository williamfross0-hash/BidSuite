"""B75c: package terms and payment terms (9.8a, 9.8 check 14).

Done when: AT-P23 (test_at_p23_package_terms_back_to_back) and AT-P24
(test_at_p24_payment_terms) pass; the B52b, B75a, B75b, B53b2, B74b and B46c2 tests still pass
(test_b52b_release and test_b75b_at_risk now mark check 14 Not applicable: it is no longer
person-confirmed). SAMPLE data only.
"""

from decimal import Decimal

import pytest
from test_b18a_steps import Team
from test_b20a_estimate import team  # noqa: F401
from test_b26a_workbook import _req
from test_b46c2_erp import _bid as _erp_bid
from test_b52a_award import PKG
from test_b52b_release import _row, today
from test_b75a_consent_ethics import _clean

from app.core.models import User
from app.estimating.models import Risk
from app.purchasing import packageterms
from app.purchasing.erp import COLUMNS, erp_lines
from app.purchasing.models import (
    CheckMark,
    TermsApproval,
    TermsDecision,
    TermsForm,
    TermsResult,
)
from app.purchasing.packageterms import TermsRefused
from app.purchasing.release import gate
from app.purchasing.releasechecks import ReleaseCheckRefused, Result, mark
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _n(text: str) -> Tracked:
    return Tracked(Decimal(text), Marker.NONE, source_ref="SAMPLE clause")


def _unknown() -> Tracked:
    return Tracked.unknown("SAMPLE not stated")


def _record(bid_id: object, by: str, *, days: Tracked, pct: Tracked, req: str = "") -> None:
    packageterms.record_terms(
        bid_id, PKG, by=by, form_used=TermsForm.COMPANY_SUBCONTRACT,  # type: ignore[arg-type]
        payment_days=days, retainage_pct=pct, retainage_release="SAMPLE on final acceptance",
        prime_req_id=req, prime_payment_days=_n("30"), prime_retainage_pct=_n("10"),
    )  # fmt: skip


def _match_rest(bid_id: object, by: str, keep: set[int]) -> None:
    """Every row but those in keep is a Match (SAMPLE)."""
    for seq in range(1, len(packageterms.ITEMS) + 1):
        if seq not in keep and seq not in (5, 6):
            packageterms.set_item(bid_id, PKG, seq, by=by, result=TermsResult.MATCH,  # type: ignore[arg-type]
                                  material="Y")  # fmt: skip


def test_at_p23_package_terms_back_to_back(team: Team) -> None:  # noqa: F811
    """AT-P23: an indemnity or liquidated-damages term that differs from the prime fails
    check 14 until the Contracts Lead approves it with a reason and a T9 risk row."""
    bid, by = _clean(team, "SAMPLE-B75C-P23")
    assert _row(bid, 14)[0] is Result.NOT_APPLICABLE  # no record yet: the person's mark
    with pytest.raises(TermsRefused, match="no package terms"):
        packageterms.set_item(bid.bid_id, PKG, 1, by=by, result=TermsResult.MATCH)
    _record(bid.bid_id, by, days=_n("30"), pct=_n("10"))
    assert len(packageterms.items(bid.bid_id, PKG)) == 12  # 10 from 7.4h, changes, schedule
    _match_rest(bid.bid_id, by, {1, 2})
    assert _row(bid, 14)[0] is Result.FAIL  # liquidated damages and indemnity still Unknown
    for seq in (1, 2):
        packageterms.set_item(bid.bid_id, PKG, seq, by=by, result=TermsResult.DIFFERENT,
                              package_value="SAMPLE sub's draft", prime_value="SAMPLE prime",
                              material="Y")  # fmt: skip
    result, reasons = _row(bid, 14)
    assert result is Result.FAIL and "liquidated damages: Different" in reasons[0]
    assert any(r.startswith("indemnity: Different") for r in reasons)
    assert gate(bid.bid_id, PKG, today())[0].startswith("Check 14 ")
    with pytest.raises(ReleaseCheckRefused, match="check 14 fails"):  # a mark cannot hide it
        mark(bid.bid_id, PKG, 14, CheckMark.NOT_APPLICABLE, by=by, reason="SAMPLE")

    with pytest.raises(TermsRefused, match="only a Contracts Lead"):
        packageterms.approve(bid.bid_id, PKG, 1, by=by, reason="SAMPLE")
    lead = str(team.lead.pk)
    with pytest.raises(TermsRefused, match="give the reason"):
        packageterms.approve(bid.bid_id, PKG, 1, by=lead, reason=" ")
    with pytest.raises(TermsRefused, match="no difference to approve"):
        packageterms.approve(bid.bid_id, PKG, 3, by=lead, reason="SAMPLE")
    packageterms.approve(bid.bid_id, PKG, 1, by=lead, reason="SAMPLE: accepted at +2% price")
    assert _row(bid, 14)[0] is Result.FAIL  # indemnity is still open
    packageterms.approve(bid.bid_id, PKG, 2, by=lead, reason="SAMPLE: insurance covers it")
    assert _row(bid, 14)[0] is Result.PASS and gate(bid.bid_id, PKG, today()) == []
    risks = Risk.objects.filter(bid=bid, risk_id__startswith="R-PT-")
    assert sorted(risks.values_list("risk_id", flat=True)) == [f"R-PT-{PKG}-01", f"R-PT-{PKG}-02"]
    assert all(r.material == "Y" for r in risks)
    assert TermsApproval.objects.get(bid=bid, seq=1).risk_id == f"R-PT-{PKG}-01"

    packageterms.set_item(bid.bid_id, PKG, 2, by=by, result=TermsResult.DIFFERENT,
                          package_value="SAMPLE new wording", material="Y")  # fmt: skip
    assert _row(bid, 14)[0] is Result.FAIL  # a change voids the approval
    packageterms.approve(bid.bid_id, PKG, 2, by=lead, reason="SAMPLE: again")
    assert _row(bid, 14)[0] is Result.PASS
    assert Risk.objects.filter(bid=bid, risk_id=f"R-PT-{PKG}-02").count() == 1  # one risk row


def test_b75c_not_material_not_applicable_and_exceptions(team: Team) -> None:  # noqa: F811
    bid, by = _clean(team, "SAMPLE-B75C-ROWS")
    _record(bid.bid_id, by, days=_n("30"), pct=_n("10"))
    _match_rest(bid.bid_id, by, {3, 4})
    packageterms.set_item(bid.bid_id, PKG, 3, by=by, result=TermsResult.DIFFERENT, material="N")
    with pytest.raises(TermsRefused, match="needs its reason"):
        packageterms.set_item(bid.bid_id, PKG, 4, by=by, result=TermsResult.NOT_APPLICABLE)
    packageterms.set_item(bid.bid_id, PKG, 4, by=by, result=TermsResult.NOT_APPLICABLE,
                          reason="SAMPLE: a PO has no insurance clause")  # fmt: skip
    assert _row(bid, 14)[0] is Result.PASS  # a Different row that is not material does not block
    packageterms.set_item(bid.bid_id, PKG, 3, by=by, result=TermsResult.UNKNOWN)
    assert _row(bid, 14)[0] is Result.PASS  # material N still
    packageterms.set_item(bid.bid_id, PKG, 3, by=by, result=TermsResult.UNKNOWN, material="Unknown")
    assert _row(bid, 14)[0] is Result.FAIL  # Unknown materiality counts as material
    first = packageterms.add_exception(bid.bid_id, PKG, by=by, clause="SAMPLE cl. 9",
                                       summary="SAMPLE supplier asks 60 days",
                                       decision=TermsDecision.REJECTED)  # fmt: skip
    assert (first.exception_id, first.decision) == ("EXC-0001", "Rejected")
    assert first.created_by_id == int(by)  # who decided
    with pytest.raises(TermsRefused, match="give the clause"):
        packageterms.add_exception(bid.bid_id, PKG, by=by, clause="", summary="x",
                                   decision=TermsDecision.ACCEPTED)  # fmt: skip
    with pytest.raises(TermsRefused, match="not a T1 row"):
        _record(bid.bid_id, by, days=_n("30"), pct=_n("10"), req="R-NONE")


def test_at_p24_payment_terms(team: Team) -> None:  # noqa: F811
    """AT-P24: sub payment terms that conflict with the prime's payment clauses are flagged,
    and the obligations reach the ERP export with the package and line IDs."""
    bid, by = _clean(team, "SAMPLE-B75C-P24")
    _req(bid, team, "R-PAY")
    _record(bid.bid_id, by, days=_n("60"), pct=_unknown(), req="R-PAY")  # prime allows 30 days
    rows = {r.seq: r for r in packageterms.items(bid.bid_id, PKG)}
    assert rows[5].result == "Different" and rows[5].prime_source == "R-PAY"
    assert (rows[5].package_value, rows[5].prime_value) == ("60 days", "30 days")
    assert rows[6].result == "Unknown" and rows[6].package_value == "Unknown % retainage"
    _match_rest(bid.bid_id, by, set())
    result, reasons = _row(bid, 14)  # no row is material, yet 5 and 6 always count
    assert result is Result.FAIL
    assert (
        "payment terms, including pay-when-paid or pay-if-paid: conflicts with the prime's"
        in (reasons[0])
    )
    assert any(r.startswith("retainage: Unknown") for r in reasons)
    lead = str(team.lead.pk)
    packageterms.approve(bid.bid_id, PKG, 5, by=lead, reason="SAMPLE: prime agrees to 60 days")
    assert _row(bid, 14)[0] is Result.FAIL  # retainage still Unknown
    _record(bid.bid_id, by, days=_n("60"), pct=_n("5"), req="R-PAY")  # same days: approval stays
    assert _row(bid, 14)[0] is Result.PASS
    _record(bid.bid_id, by, days=_n("45"), pct=_n("5"), req="R-PAY")  # new figure: voided
    assert _row(bid, 14)[0] is Result.FAIL
    _record(bid.bid_id, by, days=_n("30"), pct=_n("10"), req="R-PAY")  # within the prime's limits
    assert {r.result for r in packageterms.items(bid.bid_id, PKG) if r.seq in (5, 6)} == {"Match"}
    assert _row(bid, 14)[0] is Result.PASS


def test_at_p24_obligations_in_the_erp_export(team: Team) -> None:  # noqa: F811
    bid, user, item, second = _erp_bid(team, "SAMPLE-B75C-ERP", cui=False)
    by = str(user.pk)
    before = erp_lines(bid.bid_id)
    cols = dict(zip(COLUMNS, before[0], strict=True))
    assert cols["Package terms form"].startswith("Unknown") and cols["Package payment days"] == ""
    packageterms.record_terms(
        bid.bid_id, "PO-SAMPLE-1", by=by, form_used=TermsForm.SUPPLIER_OWN,
        payment_days=_n("60"), retainage_pct=_unknown(), retainage_release="SAMPLE at close-out",
        prime_payment_days=_n("30"), prime_retainage_pct=_n("10"),
    )  # fmt: skip
    lines = {
        r[4]: dict(zip(COLUMNS, r, strict=True)) for r in erp_lines(bid.bid_id)
    }  # keyed by Item ID
    assert set(lines) == {item, second}
    for line in lines.values():  # on every line, with the package ID and Item ID
        assert line["Package ID"] == "PO-SAMPLE-1" and line["Item ID"]
        assert line["Package terms form"] == "Supplier's own terms"
        assert line["Package payment days"] == "60"
        assert line["Package retainage percent"] == "Unknown"  # never 0 (5.1)
        assert line["Retainage release conditions"] == "SAMPLE at close-out"
        assert line["Payment terms check"] == "payment terms: Different; retainage: Unknown"
    assert isinstance(user, User)
