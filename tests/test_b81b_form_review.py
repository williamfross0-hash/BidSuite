"""B81b: form fill review (design 7.10; AT-F3).

SAMPLE data only: B18a's SAMPLE team and bids, the shipped blank SF 1442 and SAMPLE offer data.
"""

import pytest
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b30c_est_tasks import _approve_price
from test_b31a_forms import _federal
from test_b31a_forms import team as team  # noqa: F401 (fixture)

from app.forms.contracts import FormRefused
from app.forms.fills import store_fill
from app.forms.models import BlankNotApplicable, FormChangeRefused
from app.forms.offer import fill_sf1442
from app.forms.register import seed_forms
from app.forms.review import NOT_APPLICABLE, WARNING, mark_not_applicable, review, warnings

pytestmark = pytest.mark.django_db

ACCEPTANCE = "17 Calendar days to accept"
OFFER_DATE = "20c Offer date"


def _forms(bid: object) -> str:
    return f"/bids/{getattr(bid, 'bid_id')}/forms/"  # noqa: B009


def _package(bid: object) -> str:
    return f"/bids/{getattr(bid, 'bid_id')}/grids/package/"  # noqa: B009


def test_at_f3_form_fill_review(team: Team) -> None:
    """AT-F3: every blank fillable field other than the signature, certification and
    bond-execution fields is listed with its bid field and stays a warning until it is
    filled or marked Not applicable with a reason."""
    seed_forms()
    bid = _federal(team, "SAMPLE-B81B-001")
    _approve_price(bid, team)
    client = _client(team.estimator, team.estimator_secret)
    first = client.post(_forms(bid), {"action": "fill", "form": "FL-010"})
    assert first.status_code == 200, first.content.decode()

    # Listed with its bid field; the always-blank fields are never listed.
    rows = review(bid)
    labels = {r.label: r for r in rows}
    assert ACCEPTANCE in labels and OFFER_DATE in labels  # no offer data entered yet
    assert labels[ACCEPTANCE].bid_field == "Offer data: acceptance period"
    assert all(r.status == WARNING and r.bid_field for r in rows)
    never = set(fill_sf1442(bid, by=team.estimator).never_filled)
    assert never and never.isdisjoint(r.pdf_field for r in rows)

    # Each one is a warning on the Package page (the Package index, T11).
    page = client.get(_package(bid)).content.decode()
    assert 'id="notices"' in page and f"Warnings ({len(rows)})" in page
    assert f"{ACCEPTANCE} is blank (bid field: Offer data: acceptance period" in page

    # Filled: entering the offer data and filling again clears those two warnings.
    client.post(
        _forms(bid),
        {"action": "offer", "acceptance_days": "60", "offer_date": "2026-12-15",
         "signer_title": "SAMPLE President"},
    )  # fmt: skip
    client.post(_forms(bid), {"action": "fill", "form": "FL-010"})
    open_labels = {w.label for w in warnings(bid)}
    assert ACCEPTANCE not in open_labels and OFFER_DATE not in open_labels
    assert open_labels  # the fields no bid field holds stay warnings

    # Marked Not applicable: needs a reason, then it is no longer a warning.
    target = warnings(bid)[0]
    for reason in ("", "   "):
        refused = client.post(
            _forms(bid),
            {"action": "na", "fill_id": str(target.fill.fill_id),
             "pdf_field": target.pdf_field, "na_reason": reason},
        )  # fmt: skip
        assert refused.status_code == 400 and "reason" in refused.content.decode()
    assert target in warnings(bid)
    done = client.post(
        _forms(bid),
        {"action": "na", "fill_id": str(target.fill.fill_id),
         "pdf_field": target.pdf_field, "na_reason": "SAMPLE not asked for by this solicitation"},
    )  # fmt: skip
    assert done.status_code == 200 and 'id="done"' in done.content.decode()
    marked = next(r for r in review(bid) if r.pdf_field == target.pdf_field)
    assert marked.status == NOT_APPLICABLE
    assert marked.na_reason == "SAMPLE not asked for by this solicitation"
    assert target.pdf_field not in {w.pdf_field for w in warnings(bid)}
    assert "Not applicable: SAMPLE not asked for" in client.get(_forms(bid)).content.decode()
    left = len(warnings(bid))
    assert f"Warnings ({left})" in client.get(_package(bid)).content.decode()

    # The marking holds on a refill that leaves the field blank again.
    store_fill(bid, "FL-010", by=team.estimator)
    assert target.pdf_field not in {w.pdf_field for w in warnings(bid)}
    assert len(warnings(bid)) == left


def test_b81b_marking_refusals_and_records(team: Team) -> None:
    seed_forms()
    bid = _federal(team, "SAMPLE-B81B-002")
    _approve_price(bid, team)
    fill = store_fill(bid, "FL-010", by=team.estimator)
    blank = fill.blanks[0]["pdf_field"]
    with pytest.raises(FormRefused, match="bid team"):
        mark_not_applicable(bid, fill.fill_id, blank, "SAMPLE", by=team.outsider)
    with pytest.raises(FormRefused, match="not left blank"):
        mark_not_applicable(bid, fill.fill_id, "SAMPLE-field", "SAMPLE", by=team.estimator)
    with pytest.raises(FormRefused, match="newest fill"):
        mark_not_applicable(bid, fill.fill_id + 999, blank, "SAMPLE", by=team.estimator)
    mark = mark_not_applicable(bid, fill.fill_id, blank, "SAMPLE reason", by=team.estimator)
    with pytest.raises(FormRefused, match="already marked"):
        mark_not_applicable(bid, fill.fill_id, blank, "SAMPLE again", by=team.estimator)
    mark.reason = "SAMPLE edited"
    with pytest.raises(FormChangeRefused):
        mark.save()
    with pytest.raises(FormChangeRefused):
        mark.delete()
    assert BlankNotApplicable.objects.filter(bid=bid).count() == 1
    # A bid with no filled form shows no warnings on the Package index.
    other = _federal(team, "SAMPLE-B81B-003")
    page = _client(team.estimator, team.estimator_secret).get(_package(other)).content.decode()
    assert 'id="notices"' not in page
