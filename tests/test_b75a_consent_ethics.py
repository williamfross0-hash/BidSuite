"""B75a: consent to subcontract (9.8 check 12), the Ethics concern route (5.6) and the
SAM.gov re-check setting at gate G-15.

Done when (B75a part of Step 75 B75): AT-P21 (test_at_p21_consent_to_subcontract), AT-P25
(test_at_p25_ethics_concern) and AT-P26 (test_at_p26_sam_recheck_setting_missing) pass; the
B52b, B53b2 and B74b tests still pass. SAMPLE data only.
"""

import pytest
from django.utils import timezone
from test_b11a_signin import _account
from test_b18a_steps import Team
from test_b19a_grids import _file
from test_b20a_estimate import team  # noqa: F401
from test_b52a_award import PKG, _package
from test_b52b_release import _ready_package, _row, _vendor, today

from app.core import timing
from app.core.access import grant_designation
from app.core.contracts import Designation
from app.core.models import User
from app.estimating.models import Bid
from app.purchasing.consent import ConsentRefused, attach_letter, set_requirement
from app.purchasing.contracts import FlowdownApplies
from app.purchasing.ethicsconcern import (
    ConcernRefused,
    decide,
    packages_named,
    raise_concern,
    visible,
)
from app.purchasing.flowdowns import set_applies
from app.purchasing.models import (
    CheckMark,
    ConcernKind,
    ConcernTarget,
    ConsentKind,
    EthicsConcern,
    PoPackage,
    PurchasingItem,
    Quote,
)
from app.purchasing.release import ReleaseRefused, gate, set_ready
from app.purchasing.releasechecks import ReleaseCheckRefused, Result, mark
from app.rules.status import PoStatus

pytestmark = pytest.mark.django_db


def _clean(people: Team, no: str) -> tuple[Bid, str]:
    """A SAMPLE package whose only open check is none: check 5's acceptance is attached."""
    bid, by, fld = _ready_package(people, no)
    set_applies(bid.bid_id, fld, FlowdownApplies.YES, by=by, rationale="SAMPLE: applies",
                acceptance_evidence="SAMPLE-ACCEPTANCE-1")  # fmt: skip
    assert gate(bid.bid_id, PKG, today()) == []
    return bid, by


def test_at_p21_consent_to_subcontract(team: Team) -> None:  # noqa: F811
    """AT-P21: a subcontract package under a prime that requires consent fails check 12 until
    the consent letter is attached."""
    bid, by = _clean(team, "SAMPLE-B75A-P21")
    assert _row(bid, 12) == (Result.NOT_APPLICABLE, ("Not applicable: SAMPLE reason",))  # marked
    with pytest.raises(ConsentRefused, match="say whether"):
        set_requirement(bid.bid_id, PKG, by=by, required=True, basis="SAMPLE clause 52.244-2")
    with pytest.raises(ConsentRefused, match="give the basis"):
        set_requirement(bid.bid_id, PKG, by=by, required=False, basis=" ")
    with pytest.raises(ConsentRefused, match="no recorded"):
        attach_letter(bid.bid_id, PKG, by=by, evidence_file_id="1", obtained_on=today())
    set_requirement(bid.bid_id, PKG, by=by, required=True, kind=ConsentKind.CONSENT,
                    basis="SAMPLE subcontracts clause, T1 SAMPLE")  # fmt: skip
    result, reasons = _row(bid, 12)
    assert result is Result.FAIL and "no consent letter or notice attached" in reasons[0]
    assert gate(bid.bid_id, PKG, today())[0].startswith("Check 12 ")  # a mark cannot hide it
    with pytest.raises(ReleaseCheckRefused, match="check 12 fails"):
        mark(bid.bid_id, PKG, 12, CheckMark.NOT_APPLICABLE, by=by, reason="SAMPLE")
    with pytest.raises(ReleaseRefused, match="gate G-15"):
        set_ready(bid.bid_id, PKG, by=by, today=today())
    with pytest.raises(ConsentRefused, match="current file of this bid"):
        attach_letter(bid.bid_id, PKG, by=by, evidence_file_id="999999", obtained_on=today())
    letter = _file(bid, "SAMPLE-CONSENT.pdf", team.estimator)
    attach_letter(bid.bid_id, PKG, by=by, evidence_file_id=str(letter.file_id), obtained_on=today())
    assert _row(bid, 12) == (Result.PASS, ())
    assert set_ready(bid.bid_id, PKG, by=by, today=today()).status == PoStatus.READY.value


def test_b75a_consent_not_required_and_unrecorded(team: Team) -> None:  # noqa: F811
    bid, _item, by = _package(team, "SAMPLE-B75A-NR")
    assert _row(bid, 12)[0] is Result.NOT_VERIFIED
    row = set_requirement(bid.bid_id, PKG, by=by, required=False, basis="SAMPLE: no clause")
    assert row.consent_id == "CST-0001"
    assert _row(bid, 12) == (Result.NOT_APPLICABLE, ("not required: SAMPLE: no clause",))
    with pytest.raises(ConsentRefused, match="not a package"):
        set_requirement(bid.bid_id, "PO-NONE", by=by, required=False, basis="SAMPLE")


def _ethics_reviewer(people: Team) -> User:
    reviewer, _ = _account("b75a-ethics")
    grant_designation(people.admin, reviewer, Designation.ETHICS_REVIEWER)
    return reviewer


def test_at_p25_ethics_concern(team: Team) -> None:  # noqa: F811
    """AT-P25: an open Ethics concern on a package blocks its release; only the raiser, the
    Ethics Reviewer and the audit log can see it."""
    bid, by = _clean(team, "SAMPLE-B75A-P25")
    reviewer = _ethics_reviewer(team)
    vendor = _vendor(bid)
    with pytest.raises(ConcernRefused, match="describe"):
        raise_concern(bid.bid_id, by=str(team.outsider.pk), kind=ConcernKind.KICKBACK,
                      target=ConcernTarget.VENDOR, target_id=vendor, description=" ")  # fmt: skip
    with pytest.raises(ConcernRefused, match="not a vendor"):
        raise_concern(bid.bid_id, by=str(team.outsider.pk), kind=ConcernKind.KICKBACK,
                      target=ConcernTarget.VENDOR, target_id="V-NONE", description="x")  # fmt: skip
    concern = raise_concern(
        bid.bid_id,
        by=str(team.outsider.pk),
        kind=ConcernKind.CONFLICT,
        target=ConcernTarget.VENDOR,
        target_id=vendor,
        description="SAMPLE: relative owns it",
    )  # fmt: skip  (any User, not only the bid team)
    assert concern.concern_id == "ECN-0001" and packages_named(concern) == {PKG}
    assert [c.concern_id for c in visible(bid.bid_id, str(team.outsider.pk))] == ["ECN-0001"]
    assert [c.concern_id for c in visible(bid.bid_id, str(reviewer.pk))] == ["ECN-0001"]
    assert visible(bid.bid_id, by) == []  # the buyer, a team member, sees none
    assert visible(bid.bid_id, str(team.admin.pk)) == []
    lines = gate(bid.bid_id, PKG, today())
    assert lines == ["an Ethics concern naming the package is open; the Ethics Reviewer decides"]
    assert "ECN-0001" not in lines[0] and "relative" not in lines[0]
    with pytest.raises(ReleaseRefused, match="gate G-15"):
        set_ready(bid.bid_id, PKG, by=by, today=today())

    with pytest.raises(ConcernRefused, match="only the Ethics Reviewer"):
        decide(bid.bid_id, "ECN-0001", by=by, decision="SAMPLE")
    with pytest.raises(ConcernRefused, match="needs a reason"):
        decide(bid.bid_id, "ECN-0001", by=str(reviewer.pk), decision=" ")
    done = decide(bid.bid_id, "ECN-0001", by=str(reviewer.pk), decision="SAMPLE: no relation found")
    assert done.status == "Decided" and done.decided_by_id == reviewer.pk
    with pytest.raises(ConcernRefused, match="already decided"):
        decide(bid.bid_id, "ECN-0001", by=str(reviewer.pk), decision="SAMPLE again")
    assert EthicsConcern.objects.filter(bid=bid).count() == 1  # kept
    assert gate(bid.bid_id, PKG, today()) == []
    assert set_ready(bid.bid_id, PKG, by=by, today=today()).status == PoStatus.READY.value


def test_b75a_ethics_concern_on_quote_and_package(team: Team) -> None:  # noqa: F811
    bid, _item, by = _package(team, "SAMPLE-B75A-Q")
    quote = Quote.objects.filter(bid=bid).order_by("quote_id").first()
    assert quote is not None
    other = PoPackage.objects.create(bid=bid, package_id="PO-SAMPLE-2", kind="PO",
                                     created_by=team.estimator)  # fmt: skip
    raised = by
    on_quote = raise_concern(bid.bid_id, by=raised, kind=ConcernKind.IMPROPER,
                             target=ConcernTarget.QUOTE, target_id=quote.quote_id,
                             description="SAMPLE: a competitor's price was received")  # fmt: skip
    on_package = raise_concern(bid.bid_id, by=raised, kind=ConcernKind.KICKBACK,
                               target=ConcernTarget.PACKAGE, target_id=other.package_id,
                               description="SAMPLE: gift offered")  # fmt: skip
    item = PurchasingItem.objects.get(bid=bid, item_id=quote.item_id)
    assert packages_named(on_quote) == {item.package_id} == {PKG}
    assert packages_named(on_package) == {"PO-SAMPLE-2"}
    line = "an Ethics concern naming the package is open; the Ethics Reviewer decides"
    assert line in gate(bid.bid_id, PKG, today())  # the quote's package
    assert line in gate(bid.bid_id, "PO-SAMPLE-2", today())  # the package named directly


def test_at_p26_sam_recheck_setting_missing(team: Team) -> None:  # noqa: F811
    """AT-P26: with the re-check window unset, gate G-15 lists "company setting missing" and
    no package can be released."""
    bid, _item, by = _package(team, "SAMPLE-B75A-P26")
    assert timing.check3_setting(today()) == timing.SETTING_MISSING
    assert _row(bid, 3) == (Result.FAIL, ("company setting missing",))
    assert any("company setting missing" in line for line in gate(bid.bid_id, PKG, today()))
    with pytest.raises(ReleaseRefused, match="gate G-15") as refused:
        set_ready(bid.bid_id, PKG, by=by, today=timezone.localdate())
    assert any("company setting missing" in line for line in refused.value.checks)
