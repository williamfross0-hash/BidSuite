"""B25b: the T11 package index, release checks 10 and 17, and WITHDRAWN (design 7.4c T11,
5.3, 5.4, 5.6). SAMPLE data only.

Done when: test_b25b_withdrawn_needs_official_record_and_file (5.3, AT-X2) and
test_b25b_t11_checker_must_differ_from_preparer (7.4c T11).
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b19a_grids import _csv, _file
from test_b21a_markups import team as team  # noqa: PLC0414

from app.core.models import DownloadLog, User
from app.estimating import evaluation, grids, regulatory, release, transitions
from app.estimating.models import (
    Bid,
    BidAction,
    BidApproval,
    PackageItem,
    RegulationBaseline,
    RegulatoryCheck,
    ReleaseCheck,
)
from app.rules.status import BidStatus, TransitionRefused

pytestmark = pytest.mark.django_db
type Commit = Callable[..., AbstractContextManager[Any]]

T11_HEADERS = ["Package Item ID", "Required By (Req ID)", "Item", "Form Number",
               "Form Edition Required", "Form Edition Used", "Volume", "Format", "Page Limit",
               "Copies", "Signature Required (Y/N)", "Signer", "Prepared By", "Status", "File",
               "Checked By", "Check Date"]  # fmt: skip
T11 = grids.GRIDS["package"]


def _save(bid: Bid, by: User, data: dict[str, Any], row: Any = None) -> Any:
    return grids.save_row(T11, bid, by, {k: str(v) for k, v in data.items()}, row)


def _refused(bid: Bid, by: User, data: dict[str, Any], row: Any = None) -> dict[str, str]:
    with pytest.raises(grids.GridInputError) as exc:
        _save(bid, by, data, row)
    return exc.value.errors


def _verify(bid: Bid, pkg_item_id: str, edition: str, by: User) -> RegulatoryCheck:
    """A SAMPLE 4D.4 D FormEdition regulatory check for one package item, checked against
    the version's current regulation baseline (B58a: no baseline = Not verified)."""
    version = release.latest_version(bid)
    assert version is not None
    baseline = regulatory.current_baseline(bid) or RegulationBaseline.objects.create(
        bid=bid,
        version=version,
        basis="Codified FAR and DFARS",
        source_ref="SAMPLE solicitation section I",
        created_by=by,
    )
    return RegulatoryCheck.objects.create(
        bid=bid,
        version=version,
        baseline=baseline,
        rationale="SAMPLE rationale",
        subject_type="FormEdition",
        citation="SAMPLE SF 1442 edition",
        official_source="SAMPLE official source",
        section="SAMPLE section",
        url="https://www.acquisition.gov/sample-forms",
        applies="Yes",
        verified_value=edition,
        checked_by=str(by.pk),
        checked_date=date.today(),
        package_item_id=pkg_item_id,
        created_by=by,
    )


def _outcome(bid: Bid, check_id: str) -> str:
    return {c.check_id: c for c in evaluation.evaluate(bid).release_checks}[check_id].outcome


def test_b25b_withdrawn_needs_official_record_and_file(team: Team) -> None:
    """5.3: WITHDRAWN only with an approval record by the Authorized Official designation
    and a withdrawal evidence file (AT-X2)."""
    bid = _bid(team, "SAMPLE-B25B-1")
    other = _bid(team, "SAMPLE-B25B-2")
    letter = _file(bid, "SAMPLE-withdrawal.pdf", team.estimator)
    elsewhere = _file(other, "SAMPLE-other.pdf", team.estimator)

    with pytest.raises(TransitionRefused, match="approval record by the Authorized Official"):
        transitions.withdraw(bid, str(letter.file_id), by=team.estimator)
    for file_id in ("", "x", str(elsewhere.file_id)):
        with pytest.raises(TransitionRefused, match="needs an uploaded withdrawal evidence"):
            transitions.withdraw(bid, file_id, by=team.official)
    bid.refresh_from_db()
    assert bid.status == BidStatus.HOLD and not BidApproval.objects.filter(bid=bid).exists()

    record = transitions.withdraw(bid, str(letter.file_id), by=team.official)
    bid.refresh_from_db()
    assert bid.status == BidStatus.WITHDRAWN
    assert record.action == BidAction.WITHDRAW and record.person == team.official
    assert record.designation == "Authorized Official" and record.evidence == letter
    assert record.version == release.latest_version(bid) and record.on == timezone.localdate()
    with pytest.raises(TransitionRefused, match="not a Bid transition"):
        transitions.withdraw(bid, str(letter.file_id), by=team.official)
    assert BidApproval.objects.filter(bid=bid).count() == 1


def test_b25b_withdraw_a_submitted_bid(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    """B08: WITHDRAWN from SUBMITTED too (READY stand-in, as in B25a)."""
    monkeypatch.setattr(transitions, "compute_status", lambda bid: BidStatus.READY)
    bid = _bid(team, "SAMPLE-B25B-3")
    receipt = _file(bid, "SAMPLE-receipt.pdf", team.estimator)
    transitions.submit(bid, str(receipt.file_id), by=team.official)
    transitions.withdraw(bid, str(receipt.file_id), by=team.official)
    bid.refresh_from_db()
    assert bid.status == BidStatus.WITHDRAWN


def test_b25b_t11_checker_must_differ_from_preparer(team: Team) -> None:
    """7.4c T11: Checked By must differ from Prepared By, in the grid and in the database."""
    bid = _bid(team, "SAMPLE-B25B-4")
    row = {"pkg_item_id": "PI-1", "item": "SAMPLE bid form", "prepared_by": team.lead.pk}
    errors = _refused(bid, team.lead, {**row, "checked_by": team.lead.pk})
    assert errors == {"checked_by": "Checked By must differ from Prepared By (7.4c T11)"}
    assert "checked_by" in _refused(bid, team.estimator, {**row, "checked_by": team.manager.pk})

    saved = _save(bid, team.estimator, {**row, "checked_by": team.estimator.pk})
    assert saved.checked_by == team.estimator and saved.check_date == timezone.localdate()
    assert saved.version == release.latest_version(bid)

    version = release.latest_version(bid)
    assert version is not None
    with pytest.raises(IntegrityError), transaction.atomic():
        PackageItem.objects.create(
            bid=bid, version=version, pkg_item_id="PI-2", item="SAMPLE",
            prepared_by=team.lead, checked_by=team.lead, created_by=team.lead,
        )  # fmt: skip


def test_b25b_package_rules(team: Team) -> None:
    """T11: signer is the bid's Authorized Official when a signature is required; Req ID is
    a T1 row of the bid; Page Limit blank = Unknown; Form Edition Required Not verified."""
    bid = _bid(team, "SAMPLE-B25B-5")
    t1 = grids.GRIDS["compliance"]
    req = {"req_id": "R-1", "obligation": "SAMPLE", "applicability": "Not verified"}
    grids.save_row(t1, bid, team.estimator, req)
    row = {"pkg_item_id": "PI-1", "item": "SAMPLE SF 1442", "form_number": "SF 1442",
           "form_edition_required": "SAMPLE-ED-1", "signature_required": "Y"}  # fmt: skip
    assert "signer" in _refused(bid, team.estimator, row)
    assert "signer" in _refused(bid, team.estimator, {**row, "signer": team.estimator.pk})
    assert "req_id" in _refused(bid, team.estimator, {**row, "req_id": "R-404"})
    saved = _save(bid, team.estimator, {**row, "signer": team.official.pk, "req_id": "R-1",
                                         "is_price_item": "Y"})  # fmt: skip
    assert saved.form_edition_required_m == "Not verified"
    assert saved.page_limit is None and saved.page_limit_m == "Unknown"
    assert saved.signature_required is True and saved.is_price_item is True
    _verify(bid, "PI-1", "SAMPLE-ED-1", team.lead)
    saved = _save(bid, team.estimator, {**row, "signer": team.official.pk, "page_limit": 20},
                  saved)  # fmt: skip
    assert saved.form_edition_required_m == "" and saved.page_limit == 20
    assert saved.page_limit_m == ""


def test_b25b_check_10_follows_the_t11_editions(team: Team) -> None:
    """T12 check 10 passes only when every T11 form row uses the verified required edition
    or explains the difference (7.4c T11 column 6)."""
    bid = _bid(team, "SAMPLE-B25B-6")
    proof = _file(bid, "SAMPLE-forms-check.pdf", team.estimator)
    form = {"pkg_item_id": "PI-1", "item": "SAMPLE SF 1442", "form_number": "SF 1442",
            "form_edition_required": "SAMPLE-ED-2", "form_edition_used": "SAMPLE-ED-1"}  # fmt: skip
    row = _save(bid, team.estimator, form)

    def record(result: str, **kw: Any) -> ReleaseCheck:
        return release.record_check(bid, "10", result=result, by=team.estimator, **kw)

    with pytest.raises(grids.GridInputError, match="PI-1: Form Edition Required is Not verified"):
        record("Pass", evidence=proof)
    with pytest.raises(grids.GridInputError, match="check 10 applies"):
        record("N/A", na_reason="SAMPLE")
    _verify(bid, "PI-1", "SAMPLE-ED-2", team.lead)
    with pytest.raises(grids.GridInputError, match="differs and carries no explanation"):
        record("Pass", evidence=proof)
    _save(bid, team.estimator, {**form, "edition_explanation": "SAMPLE buyer allows ED-1"}, row)
    record("Pass", evidence=proof)
    assert _outcome(bid, "10") == "Passed"

    _save(bid, team.estimator, {**form, "pkg_item_id": "PI-2"})  # a new, unverified form row
    assert _outcome(bid, "10") == "Failed"


def test_b25b_check_17_needs_the_official_record(team: Team) -> None:
    """5.6 release check 17: passes only with the Authorized Official's approval record
    (AT-R4's rule; B60 owns the named AT-R4 test)."""
    bid = _bid(team, "SAMPLE-B25B-7")
    proof = _file(bid, "SAMPLE-independent-price.pdf", team.estimator)
    with pytest.raises(grids.GridInputError, match="Authorized Official's record"):
        release.record_check(bid, "17", result="Pass", evidence=proof, by=team.estimator)
    row = ReleaseCheck.objects.get(bid=bid, check_id="17")
    row.result, row.evidence, row.checked_by = "Pass", proof, team.estimator  # bypasses the API
    row.save()
    assert _outcome(bid, "17") == "Failed"

    with pytest.raises(grids.GridInputError, match="only the bid's Authorized Official"):
        release.record_independent_price(bid, str(proof.file_id), by=team.estimator)
    with pytest.raises(grids.GridInputError) as refused:
        release.record_independent_price(bid, "", by=team.official)
    assert "evidence" in refused.value.errors
    record = release.record_independent_price(bid, str(proof.file_id), by=team.official)
    assert record.action == BidAction.INDEPENDENT_PRICE and record.evidence == proof
    row.refresh_from_db()
    assert row.result == "Pass" and row.checked_by == team.official
    assert _outcome(bid, "17") == "Passed"


def test_b25b_package_grid_and_status_page(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    """The T11 grid: Word headers in order, export download-logged; the status page offers
    Withdraw and check 17 and refuses a person who is not the Authorized Official."""
    bid = _bid(team, "SAMPLE-B25B-8")
    letter = _file(bid, "SAMPLE-withdrawal.pdf", team.estimator)
    _save(bid, team.estimator, {"pkg_item_id": "PI-1", "item": "SAMPLE volume 1"})
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert reverse("bid_grid", args=[bid.bid_id, "package"]) in page

    page = client.get(reverse("bid_grid", args=[bid.bid_id, "package"])).content.decode()
    places = [page.find(f">{h}</a>") for h in T11_HEADERS]
    assert -1 not in places and places == sorted(places)
    with django_capture_on_commit_callbacks(execute=True):
        r = client.get(reverse("bid_grid_export", args=[bid.bid_id, "package"]))
    lines = _csv(r)
    assert lines[0] == T11_HEADERS and lines[1][:3] == ["PI-1", "", "SAMPLE volume 1"]
    assert DownloadLog.objects.get(file_ref=f"grid:T11:{bid.bid_id}").outcome == "Allowed"

    status = reverse("bid_status", args=[bid.bid_id])
    page = client.get(status).content.decode()
    assert 'id="withdraw-form"' in page and 'id="independent-price-form"' in page
    r = client.post(status, {"action": "withdraw", "file": str(letter.file_id)})
    assert (
        r.status_code == 400 and "approval record by the Authorized Official" in r.content.decode()
    )
    r = client.post(status, {"action": "independent_price", "file": str(letter.file_id)})
    assert r.status_code == 400 and "only the bid&#x27;s Authorized Official" in r.content.decode()
    bid.refresh_from_db()
    assert bid.status == BidStatus.HOLD
