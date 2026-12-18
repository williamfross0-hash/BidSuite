"""B37: takeoff QA runner (fourteen 8.4 checks) and the READY FOR QUOTING label (8.5).

Done when: AT-T1 passes (test_at_t1_takeoff_never_zero). SAMPLE drawings are made by
WeasyPrint (B34/B35a helpers); nothing is real bid data.
"""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import _register, _sheet
from test_b36_detail import _run

from app.estimating.models import Bid, Rfi
from app.rules.contracts import Marker
from app.rules.status import TakeoffStatus
from app.rules.tracked import Tracked
from app.takeoff import intake, qa
from app.takeoff.detail import change_line, save_line
from app.takeoff.models import DetailLine

# Checks a READY test stands in for (built in B64a: legend dispositions, easy-to-miss checklist).
UNBUILT = (qa.LEGEND, qa.EASY)


def _n(value: str) -> Tracked:
    return Tracked(Decimal(value), Marker.NONE, source_ref="SAMPLE entry")


@pytest.fixture
def later_checks() -> Iterator[None]:
    """SAMPLE stand-ins for the checks later blocks build (B41, B64, B68), restored after."""
    for name in UNBUILT:
        qa.register_check(name, lambda bid: qa.Outcome(qa.Result.PASS, ("SAMPLE stand-in",)))
    yield
    for name in UNBUILT:
        qa.register_check(name, None)


def _answer_all(bid: Bid, people: Team) -> None:
    intake.open_intake(bid, units="Imperial", by=people.manager)
    for key, _label in intake.QUESTIONS:
        intake.answer(bid, key, f"SAMPLE answer {key}", by=people.manager)


def _row(report: qa.QaReport, name: str) -> qa.CheckRow:
    return next(r for r in report.rows if r.name == name)


def _rfi(bid: Bid, people: Team, rfi_id: str) -> Rfi:
    rfi = Rfi(bid=bid, rfi_id=rfi_id, origin="Takeoff", question="SAMPLE hidden run length?",
              created_by=people.manager)  # fmt: skip
    setattr(rfi, "impact_price", Tracked.unknown("SAMPLE"))  # noqa: B010
    rfi.save()
    return rfi


@pytest.mark.django_db
@pytest.mark.usefixtures("later_checks")
def test_at_t1_takeoff_never_zero(team: Team) -> None:  # noqa: F811
    """AT-T1: an unmeasurable item stays Unknown with an RFI, never 0; without an open RFI
    the label is DRAFT with the blocker listed."""
    run = _run(team)  # 15 LF measured on a sheet with a passing scale check
    bid = run.bid
    change_line(run, by=team.manager, values={"waste": _n("0.05")})
    _answer_all(bid, team)
    hidden = save_line(bid, package="MECH", description="SAMPLE run hidden behind a wall",
                       method="Counted", unit="LF", raw_quantity=Tracked.unknown("SAMPLE"),
                       confidence="Low", waste=_n("0.05"), by=team.manager, texts={})  # fmt: skip

    report = qa.run(bid)
    assert report.label is TakeoffStatus.DRAFT and not report.ready
    assert _row(report, qa.QUANTITY).result is qa.Result.FAIL
    assert _row(report, qa.QUANTITY).details == (f"{hidden.item_id}: quantity Unknown and no RFI",)
    assert any(b.startswith("7. Every in-scope item") for b in report.blockers)
    assert "an in-scope item has neither a quantity nor an open RFI" in report.blockers
    refoot = _row(report, qa.REFOOT)  # the total is the known subtotal + the Unknown count
    assert refoot.result is qa.Result.PASS and refoot.details == (
        "MECH LF: 15.7500 known + 1 Unknown",
    )
    totals = qa.package_totals(bid)[("MECH", "LF")]
    assert (totals.known_subtotal, totals.unknown_count) == (Decimal("15.75"), 1)
    assert totals.as_tracked().marker is Marker.UNKNOWN and totals.as_tracked().value is None
    low = _row(report, qa.LOW)
    assert low.result is qa.Result.INFORMATION and low.details == (
        f"{hidden.item_id}: {hidden.description}",
    )

    rfi = _rfi(bid, team, "RFI-SAMPLE-37")
    change_line(hidden, by=team.manager, values={"linked_rfi_id": rfi.rfi_id})
    report = qa.run(bid)
    assert report.ready and report.blockers == ()
    assert qa.label(bid) == ("READY FOR QUOTING", ())
    saved = DetailLine.objects.get(pk=hidden.pk)  # still Unknown, never 0
    assert getattr(saved, "raw_quantity").marker is Marker.UNKNOWN  # noqa: B009
    assert getattr(saved, "raw_quantity").value is None  # noqa: B009
    assert _row(report, qa.REASONABLE).result is qa.Result.WARNING  # listed, does not block

    rfi.response = "SAMPLE answered"
    rfi.save()
    text, blockers = qa.label(bid)
    assert text == "DRAFT, NOT READY FOR QUOTING"
    assert f"{hidden.item_id}: quantity Unknown and RFI RFI-SAMPLE-37 is not open" in blockers[0]


@pytest.mark.django_db
def test_fourteen_checks_in_design_order(team: Team) -> None:  # noqa: F811
    run = _run(team)
    report = qa.run(run.bid)
    assert [r.number for r in report.rows] == list(range(1, 15))
    assert tuple(r.name for r in report.rows) == qa.NAMES and len(qa.NAMES) == 14
    assert _row(report, qa.LEGEND).result is qa.Result.PASS  # no legend rows (B64a)
    assert _row(report, qa.EASY).result is qa.Result.FAIL  # package not answered (B64a)
    for name in (qa.SCHEDULE, qa.DOUBLE):  # built in B68b; nothing to find here
        assert _row(report, name).result is qa.Result.PASS
    assert _row(report, qa.ASSEMBLY).result is qa.Result.PASS  # nothing expanded (B109d)
    for name in (qa.REASONABLE,):
        assert _row(report, name).result is qa.Result.WARNING and not _row(report, name).blocks
    assert _row(report, qa.PROGRESS).result is qa.Result.INFORMATION
    assert _row(report, qa.ASSUMPTIONS).result is qa.Result.FAIL  # intake not answered
    assert report.label is TakeoffStatus.DRAFT
    assert report.notice.startswith("Quantities are AI-assisted")
    with pytest.raises(ValueError, match="not an 8.4 check"):
        qa.register_check("SAMPLE check", lambda bid: qa.Outcome(qa.Result.PASS))


@pytest.mark.django_db
@pytest.mark.usefixtures("later_checks")
def test_sheet_scale_and_remeasure_checks_fail(team: Team) -> None:  # noqa: F811
    run = _run(team)
    bid = run.bid
    change_line(run, by=team.manager, values={"waste": _n("0")})
    _answer_all(bid, team)
    assert qa.run(bid).ready

    unchecked = _sheet(team, check=False)  # no scale check yet
    report = qa.run(bid)
    assert _row(report, qa.SHEETS).result is qa.Result.FAIL
    assert _row(report, qa.SHEETS).details == (
        f"{unchecked.label}: not used and not marked Not used with a reason",
    )

    scaled = save_line(bid, package="MECH", description="SAMPLE scaled duct", method="Scaled",
                       unit="LF", raw_quantity=_n("10"), confidence="Medium", waste=_n("0"),
                       sheet=unchecked, by=team.manager, texts={})  # fmt: skip
    report = qa.run(bid)
    assert _row(report, qa.SHEETS).result is qa.Result.PASS
    assert _row(report, qa.SCALE).details == (
        f"{scaled.item_id}: {unchecked.label}: no scale check yet",
    )

    scaled.remeasure = True
    scaled.save()
    report = qa.run(bid)
    assert _row(report, qa.REMEASURE).details == (f"{scaled.item_id}: re-measure flag",)
    assert not report.ready and any(b.startswith("9. Lines re-measured") for b in report.blockers)


@pytest.mark.django_db
def test_qa_page_shows_label_and_checks(team: Team) -> None:  # noqa: F811
    sheet = _register(team, "")
    url = reverse("takeoff_qa", args=[sheet.bid.bid_id])
    response = _client(team.estimator, team.estimator_secret).get(url)
    html = response.content.decode()
    assert response.status_code == 200
    assert "DRAFT, NOT READY FOR QUOTING" in html and 'data-ready="no"' in html
    assert html.count('<tr data-result="') == 14 and "Quantities are AI-assisted" in html
    assert Client().get(url).status_code == 302  # signed out: to the sign-in page
    assert _client(team.admin, team.admin_secret).get(url).status_code == 403
    # B64c: the page takes the checklist forms; a POST with no action is refused
    assert _client(team.estimator, team.estimator_secret).post(url).status_code == 400
