"""B137: an addendum document that nobody recorded is never missed (bsbugs BS-036, BS-015;
design 7.3, 7.8a, 7.10, 7.4c T12 check 1). SAMPLE data only."""

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b31a_forms import _federal, _sf30, _stored
from test_b34_takeoff import _pdf, team  # noqa: F401

from app.core.models import BidFile
from app.estimating import addendumdocs, evaluation, navigation, uploadchecks
from app.estimating.acceptance import Outcome
from app.estimating.models import Bid, ChangeEvent, ChangeTrigger, Document
from app.forms.contracts import FormRefused
from app.forms.offer import fill_sf1442
from app.forms.sf30 import acknowledge, import_sf30

pytestmark = pytest.mark.django_db


def _doc(bid: Bid, doc_id: str, file: BidFile, by: Any, kind: str = "Addendum") -> Document:
    row = Document(bid=bid, doc_id=doc_id, file_name=file.name, attachment=file,
                   sha256=file.sha256, document_type=kind, marking="None",
                   date_received=date(2026, 12, 1),
                   created_by=by)  # fmt: skip
    row.save()
    return row


def test_b137_an_unrecorded_addendum_holds_the_sf1442_and_check_1(team: Team) -> None:  # noqa: F811
    bid = _federal(team, "SAMPLE-B137-1")
    for n in ("1", "2"):
        _doc(bid, f"D-00{n}", _file(bid, f"SAMPLE-A{n}.pdf", team.estimator), team.estimator)
    _doc(bid, "D-003", _file(bid, "SAMPLE-spec.pdf", team.estimator), team.estimator, "Specs")
    assert [d.doc_id for d in addendumdocs.unrecorded(bid)] == ["D-001", "D-002"]
    with pytest.raises(FormRefused, match="D-001 SAMPLE-A1.pdf is registered as an addendum"):
        fill_sf1442(bid, by=team.estimator)
    assert addendumdocs.check01(bid).outcome is Outcome.FAILED
    hold = next(h for h in evaluation.evaluate(bid).hold_reasons if addendumdocs.QA_ID in h.text)
    assert navigation.hold_place(bid, hold).target == "bid_record_change"

    client = _client(team.estimator, team.estimator_secret)
    forms = client.get(reverse("bid_forms", args=[bid.bid_id])).content.decode()
    assert 'id="unrecorded"' in forms and "2 addendum documents not recorded yet" in forms
    url = reverse("bid_record_change", args=[bid.bid_id])
    assert "Addendum documents not recorded yet (2)" in client.get(url).content.decode()
    wrong = {"trigger": ChangeTrigger.WAGE_CHANGE.value, "detail": "SAMPLE", "doc": "D-001"}
    refused = client.post(url, wrong)
    assert refused.status_code == 400 and "choose Addendum" in refused.content.decode()
    assert not ChangeEvent.objects.filter(bid=bid).exists()  # nothing half saved
    good = {"trigger": ChangeTrigger.ADDENDUM.value, "detail": "SAMPLE Addendum 1", "doc": "D-001"}
    assert client.post(url, good).status_code == 302
    # the second document came with the same addendum: linked without reopening again
    change = ChangeEvent.objects.get(bid=bid)
    client.post(url, {"action": "link", "change": str(change.pk), "doc": "D-002"})
    assert addendumdocs.unrecorded(bid) == [] and ChangeEvent.objects.filter(bid=bid).count() == 1
    # recorded but not acknowledged: check 1 still fails, then passes
    assert "not acknowledged" in addendumdocs.check01(bid).reasons[0]
    acknowledge(change, "0001", None, by=team.estimator)
    assert addendumdocs.check01(bid).outcome is Outcome.PASSED
    with pytest.raises(addendumdocs.LinkRefused, match="D-003"):
        addendumdocs.link(change, ["D-003"], by=team.estimator)


def test_b137_importing_the_sf30_records_its_document(team: Team) -> None:  # noqa: F811
    bid = _federal(team, "SAMPLE-B137-2")
    file = _stored(bid, "SAMPLE-SF30.pdf", _sf30("SAMPLE-0001", "12/01/2026"), team.estimator)
    _doc(bid, "D-001", file, team.estimator, "SF 30 Amendment")
    import_sf30(bid, str(file.file_id), by=team.estimator)
    assert addendumdocs.unrecorded(bid) == []


def test_b137_a_supplier_quote_is_never_an_addendum(
    team: Team,  # noqa: F811
    settings: Any,
    tmp_path: Path,
) -> None:
    """BS-015: a quote that acknowledges Amendment 0001 was proposed as an addendum."""
    settings.BIDSUITE_FILES_ROOT = tmp_path
    bid = _bid(team, "SAMPLE-B137-3")
    data = _pdf(["SAMPLE quote. Acknowledges Amendment 0001."])
    quote = _stored(bid, "SAMPLE-Q1.pdf", data, team.estimator)
    # BS-097 (owner, 2026-12-28): a line that only acknowledges an addendum does not make the
    # file one, whatever its category.
    assert uploadchecks.check(bid, quote) is None
    quote.categories = ["Proprietary quotes"]
    assert uploadchecks.check(bid, quote) is None
    # an addendum that asks bidders to acknowledge it is still proposed, by its own title line
    real = _pdf(["SAMPLE ADDENDUM NO. 2\nBidders shall acknowledge receipt of this addendum."])
    found = uploadchecks.check(bid, _stored(bid, "SAMPLE-notice.pdf", real, team.estimator))
    assert found is not None and found.kind == uploadchecks.ADDENDUM
    form = _pdf(["STANDARD FORM 30 - acknowledge receipt of this amendment"])
    found = uploadchecks.check(bid, _stored(bid, "SAMPLE-form.pdf", form, team.estimator))
    assert found is not None and found.kind == uploadchecks.ADDENDUM
    named = _pdf(["SAMPLE quote. Addendum 1 acknowledged."])
    found = uploadchecks.check(bid, _stored(bid, "SAMPLE Addendum 3.pdf", named, team.estimator))
    assert found is not None and found.kind == uploadchecks.ADDENDUM  # the file name still counts
