"""B54b: design 7.4f qualifications, flowdown exceptions, release check 15 and the F-10
Service quote rule; 7.3b / 7.4e package revisions and the quote distribution log (AT-SC4,
AT-SC6, AT-E12; SAMPLE data only).

SAMPLE bids are B24a's `_bid_with_estimate` (priced T5 MP-EST-0001) and B18a's `_bid`.
"""

from __future__ import annotations

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team, _bid, _ok, _through
from test_b19a_grids import _file
from test_b20a_estimate import _calc, _item, _na, _t
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b22_quotes import _quote
from test_b24_reconcile import _bid_with_estimate

from app.core.models import User
from app.estimating import evaluation, grids, release, scope, scopeterms, steps
from app.estimating.acceptance import Outcome
from app.estimating.contracts import ProcurementPhase
from app.estimating.estimate import save_line
from app.estimating.grids import GridInputError
from app.estimating.models import (
    Bid,
    EstimateLine,
    PackageRevision,
    Qualification,
    QuoteDistribution,
    TradePackage,
)
from app.estimating.steps import StepRefused
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db


def _check15(bid: Bid) -> evaluation.CheckLine:
    return next(c for c in evaluation.evaluate(bid).release_checks if c.check_id == "15")


def _t1(bid: Bid, by: User, req_id: str, obligation: str) -> None:
    data = {"req_id": req_id, "obligation": obligation, "applicability": "Not verified"}
    grids.save_row(grids.GRIDS["compliance"], bid, by, data)


def test_at_sc4_exclusions_only_where_permitted(team: Team) -> None:
    """AT-SC4 (7.4f F-5, release check 15): a sealed bid whose solicitation permits no
    exclusions fails check 15 when an exclusion is disclosed."""
    bid = _bid_with_estimate(team, "SAMPLE-B54B-SC4")
    bid.procurement_phase = ProcurementPhase.SEALED_BID.value
    bid.save()
    by = team.estimator
    _t1(bid, by, "R-EXCL", "SAMPLE: no exclusions, qualifications or substitutions")
    scopeterms.record_permission(bid, "R-EXCL", "No", by=by)
    evidence = _file(bid, "SAMPLE check 15 evidence.pdf", by)

    # Nothing disclosed: the automatic part passes; the T12 row is still recorded by hand.
    assert scopeterms.check15(bid).outcome is Outcome.PASSED
    release.record_check(bid, "15", result="Pass", by=by, evidence=evidence)
    assert _check15(bid).outcome == Outcome.PASSED.value

    scope.add_exclusion(bid, "EX-001", "SAMPLE insulation", "SAMPLE by owner", "Estimator", by=by)
    line = _check15(bid)
    assert line.outcome == Outcome.FAILED.value
    assert line.reasons == (
        "the solicitation (T1 R-EXCL) does not permit it: exclusion EX-001 is disclosed",
    )
    assert any(
        h.text.startswith("Release check 15 ") for h in evaluation.evaluate(bid).hold_reasons
    )
    with pytest.raises(GridInputError, match="does not permit it"):
        release.record_check(bid, "15", result="Pass", by=by, evidence=evidence)

    # Not disclosed: not counted. A substitution is; a clarification is not.
    scope.add_exclusion(
        bid, "EX-001", "SAMPLE insulation", "SAMPLE by owner", "Estimator", by=by, disclosed=False
    )
    assert _check15(bid).outcome == Outcome.PASSED.value
    scopeterms.add_qualification(bid, "Q-001", "Clarification", "SAMPLE clarification", by=by)
    assert _check15(bid).outcome == Outcome.PASSED.value
    scopeterms.add_qualification(bid, "Q-002", "Substitution", "SAMPLE equal valve", by=by)
    assert _check15(bid).reasons == (
        "the solicitation (T1 R-EXCL) does not permit it: substitution Q-002 is disclosed",
    )

    # The step 2 T1 answer decides: Unknown is Not verified (still holds), Yes passes.
    scopeterms.record_permission(bid, "R-EXCL", "Unknown", by=by)
    assert _check15(bid).outcome == Outcome.NOT_VERIFIED.value
    scopeterms.record_permission(bid, "R-EXCL", "Yes", by=by)
    assert _check15(bid).outcome == Outcome.PASSED.value


def test_at_sc6_service_line_has_no_contractor_labor(team: Team) -> None:
    """AT-SC6 (7.4f F-10, 8.6): a service cleaning line cannot carry contractor labor cost."""
    bid = _bid(team, "SAMPLE-B54B-SC6")
    by = team.estimator
    _item(bid, team, "SV-EST-0001")
    scope.assign(bid, "SV-EST-0001", "Service quote", by=by)
    with pytest.raises(GridInputError) as refused:
        save_line(bid, "SV-EST-0001", _calc(), by=by)
    assert set(refused.value.errors) == {"prod_rate", "mat_unit_cost", "equip_hours"}
    assert "Not applicable on a Service quote item" in refused.value.errors["prod_rate"]
    assert not EstimateLine.objects.filter(bid=bid, item_id="SV-EST-0001").exists()

    service = _calc(
        prod_rate=_na("SAMPLE cleaning by the service quote"),
        mat_unit_cost=_na("SAMPLE in the service quote"),
        equip_hours=_na("SAMPLE in the service quote"),
        sub_cost=_t("900"),
    )
    line = save_line(bid, "SV-EST-0001", service, by=by)
    assert getattr(line, "labor_cost").marker is Marker.NOT_APPLICABLE  # noqa: B009

    # The other way round: a line with contractor labor cannot be assigned Service quote.
    _item(bid, team, "SV-EST-0002")
    save_line(bid, "SV-EST-0002", _calc(equip_hours=_na("SAMPLE none")), by=by)
    with pytest.raises(GridInputError, match="F-10"):
        scope.assign(bid, "SV-EST-0002", "Service quote", by=by)
    scope.assign(bid, "SV-EST-0002", "Self-perform", by=by)


def test_at_e12_preliminary_scope_map(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    """AT-E12 (7.3b, 7.4e): step 5 starts from a step 2 preliminary scope map; a new package
    revision flags quotes against the old revision."""
    bid = _bid(team, "SAMPLE-B54B-E12")
    by, me = team.estimator, str(team.estimator.pk)
    _through(team, bid, 1)
    scope.add_package(bid, "PK-SUB", "SAMPLE insulation", by=by, performer="Subcontract")
    with pytest.raises(GridInputError, match="no scope map"):
        scopeterms.issue_revision(bid, "PK-SUB", by=by)

    monkeypatch.setitem(steps.OUTPUT_PROBES, "preliminary_scope_map", lambda b: True)
    monkeypatch.setitem(
        steps.OUTPUT_PROBES, "scope_map", lambda b: False
    )  # B95: only the preliminary one
    assert steps.start_step(bid.bid_id, 5, by=me).state == "in_progress"
    assert scopeterms.issue_revision(bid, "PK-SUB", by=by) == "P1"
    quote_file = _file(bid, "SAMPLE quote LV-001.pdf", by)
    _quote(bid, team, "LV-001", quote_file.pk, work_package="PK-SUB", selected="Y")
    scopeterms.record_distribution(
        bid, "PK-SUB", "SAMPLE Insulation Co", by=by, quote_level_id="LV-001", covers_revision="Yes"
    )
    assert scopeterms.revision_flags(bid) == []

    # Step 6 may be drafted early but still cannot be accepted before step 4 (7.3b).
    steps.start_step(bid.bid_id, 6, by=me)
    with pytest.raises(StepRefused, match="step:4"):
        steps.try_accept(bid.bid_id, 6, _ok(team.manager, "Bid Manager"))

    # Step 4's scope map differs: a new revision; the P1 quote is flagged until confirmed.
    monkeypatch.setitem(steps.OUTPUT_PROBES, "scope_map", lambda b: True)
    assert scopeterms.issue_revision(bid, "PK-SUB", by=by) == "R2"
    package = TradePackage.objects.get(bid=bid, package_id="PK-SUB")
    assert [r.revision for r in PackageRevision.objects.filter(bid=bid).order_by("seq")] == [
        "P1",
        "R2",
    ]
    assert scopeterms.current_revision(package).revision == "R2"  # type: ignore[union-attr]
    old = QuoteDistribution.objects.get(bid=bid, package="PK-SUB", package_revision="P1")
    assert old.covers_revision == "No"
    assert scopeterms.revision_flags(bid) == [
        "Quote LV-001 from SAMPLE Insulation Co is against PK-SUB revision P1, not R2 "
        "(covers_revision No)"
    ]
    scopeterms.confirm_coverage(bid, "PK-SUB", "SAMPLE Insulation Co", "LV-001", by=by)
    assert scopeterms.revision_flags(bid) == []
    old.refresh_from_db()
    assert old.covers_revision == "No"  # the old revision's record is kept as it was


def test_b54b_database_rules(team: Team) -> None:
    """Refusals: kind and covers_revision lists, composite FKs to T1 and T7, outsiders."""
    bid = _bid(team, "SAMPLE-B54B-DB")
    by = team.estimator
    with pytest.raises(GridInputError, match="must be one of"):
        scopeterms.add_qualification(bid, "Q-1", "Wish", "SAMPLE", by=by)
    with pytest.raises(GridInputError, match="refused by the database"):
        scopeterms.add_qualification(
            bid, "Q-1", "Qualification", "SAMPLE", by=by, permitted_req_id="R-NONE"
        )
    with pytest.raises(GridInputError, match="refused by the database"):
        scopeterms.add_flowdown_exception(bid, "LV-NONE", "R-NONE", "SAMPLE", by=by)
    _t1(bid, by, "R-FD", "SAMPLE flowdown clause")
    quote_file = _file(bid, "SAMPLE quote LV-002.pdf", by)
    _quote(bid, team, "LV-002", quote_file.pk)
    row = scopeterms.add_flowdown_exception(bid, "LV-002", "R-FD", "SAMPLE takes exception", by=by)
    assert row.exception == "SAMPLE takes exception"
    with pytest.raises(GridInputError, match="refused by the database"):
        scopeterms.record_permission(bid, "R-NONE", "No", by=by)
    with pytest.raises(GridInputError, match="only the bid team"):
        scopeterms.record_permission(bid, "R-FD", "No", by=team.admin)

    scope.add_package(bid, "PK-1", "SAMPLE package", by=by)
    with pytest.raises(GridInputError, match="no released revision"):
        scopeterms.record_distribution(bid, "PK-1", "SAMPLE Sub", by=by)
    with pytest.raises(GridInputError, match="must be one of"):
        scopeterms.record_distribution(bid, "PK-1", "SAMPLE Sub", by=by, covers_revision="Maybe")
    with pytest.raises(GridInputError, match="not a trade package"):
        scopeterms.issue_revision(bid, "PK-NONE", by=by)

    version = release.latest_version(bid)
    assert version is not None
    with pytest.raises(IntegrityError), transaction.atomic():
        Qualification.objects.create(
            bid=bid, version=version, qual_id="Q-RAW", kind="Wish", text="SAMPLE", created_by=by
        )
