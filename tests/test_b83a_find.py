"""B83a: find anything, what changed and how to clear a hold (design 11.2a "Find anything",
"What changed", "How to clear a hold"; 6.3 recent_view; 7.9b). SAMPLE accounts and bids
only; dates come from the server clock and the bid's own records, never a fixed day."""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _accept, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)

from app.core import help as helptopics
from app.core.models import BidFile, Item, ItemOrigin
from app.estimating import evaluation, practice, search, whatchanged
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.evaluation import Kind
from app.estimating.models import Bid, ChangeEvent, ChangeTrigger, RecentView, Rfi, SubInvitation
from app.forms.models import FormRecord
from app.forms.register import seed_forms
from app.purchasing.models import Vendor
from app.rules.categories import InformationCategory
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


def _labels(user: object, query: str) -> set[tuple[str, str]]:
    return {(h.kind, h.label) for h in search.search(user, query)}  # type: ignore[arg-type]


def test_at_ui6_search(team: Team, settings: Any, tmp_path: Path) -> None:
    """AT-UI6: the search box finds bids, pages, Item IDs, RFIs, suppliers, documents and
    form numbers; it returns only records the person may open; a CUI or export-controlled
    bid is found only by its team."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path / "files")  # seed_forms stores form files
    helptopics.seed_help()
    seed_forms()
    by = team.estimator
    bid = _bid(team, "SAMPLE-B83A-1")
    Item.objects.create(
        bid=bid,
        item_id="SAMPLE-B83A-EST-0001",
        origin=ItemOrigin.TAKEOFF,
        description="SAMPLE pipe",
        current_rev="0",
        created_by=by,
    )
    rfi = Rfi(bid=bid, rfi_id="RFI-B83A-1", origin="Estimating", question="SAMPLE?", created_by=by)
    setattr(rfi, "impact_price", Tracked.unknown("SAMPLE"))  # noqa: B010
    rfi.save()
    Vendor.objects.create(bid=bid, vendor_id="V-1", legal_name="SAMPLE Pipe Supply", created_by=by)
    SubInvitation.objects.create(
        bid=bid,
        invitation_id="INV-1",
        package="SAMPLE package",
        vendor="SAMPLE Valve Works",
        invited_on=date.today(),
        created_by=by,
    )
    BidFile.objects.create(
        bid_ref=str(bid.bid_id),
        name="SAMPLE-B83A-drawings.pdf",
        revision=1,
        sha256="0" * 64,
        size=1,
        uploaded_by=str(by.pk),
        path="sample/sample.pdf",
    )
    form = FormRecord.objects.exclude(form_no="").order_by("form_id").first()
    assert form is not None

    found = {
        "SAMPLE-B83A-1": ("Bid", bid.name),
        "approvals": ("Page", "Approvals"),
        "B83A-EST-0001": ("Item ID", "SAMPLE-B83A-EST-0001"),
        "rfi-b83a": ("RFI", "RFI-B83A-1"),
        "pipe supply": ("Supplier", "SAMPLE Pipe Supply"),
        "valve works": ("Supplier", "SAMPLE Valve Works"),
        "b83a-drawings": ("Document", "SAMPLE-B83A-drawings.pdf"),
        form.form_no: ("Form number", form.form_no),
    }
    client = _client(by, team.estimator_secret)
    for query, hit in found.items():
        assert hit in _labels(by, query), query
        page = client.get(reverse("search"), {"q": query})
        assert page.status_code == 200 and hit[1] in page.content.decode()
        for result in search.search(by, query):  # every result opens for the person
            assert client.get(result.url).status_code == 200, result
    for result in search.search(by, "SAMPLE"):  # every result opens for the person
        assert client.get(result.url).status_code == 200, result

    # Only what the person may open: an outsider finds none of the bid's records, and the
    # estimator does not find the outsider's own practice bid.
    for query in found:
        if found[query][0] not in ("Page", "Form number"):
            assert not _labels(team.outsider, query), query
    assert ("Page", "Reports") not in _labels(by, "reports")  # Reports: Bid Managers only
    assert ("Page", "Reports") in _labels(team.manager, "reports")
    own = practice.start(team.outsider, "SAMPLE-1")
    assert ("Bid", own.name) in _labels(team.outsider, own.bid_no)
    assert not _labels(by, own.bid_no)
    assert not _labels(team.admin, "SAMPLE")  # Administrators open no bid (4A)
    admin = _client(team.admin, team.admin_secret).get(reverse("administration"))
    assert admin.status_code == 200 and 'id="site-search"' not in admin.content.decode()
    assert 'id="site-search"' not in client.get(reverse("defaults")).content.decode()

    # A CUI or export-controlled bid is found only by its team.
    for category in (InformationCategory.CUI, InformationCategory.EXPORT_CONTROLLED):
        restricted = _bid(team, f"SAMPLE-B83A-{category.name}", categories=frozenset({category}))
        assert ("Bid", restricted.name) in _labels(team.lead, restricted.bid_no)  # team
        assert not _labels(team.outsider, restricted.bid_no)

    # The box is on every page a signed-in person opens, below the tip; Ctrl+K moves to it.
    for url in (reverse("home"), reverse("bid_page", args=[bid.bid_id]), reverse("library")):
        body = client.get(url).content.decode()
        assert 'id="site-search"' in body and 'aria-keyshortcuts="Control+K"' in body, url
        assert body.index('id="site-search"') < body.index("<main")
    signed_out = client.__class__().get(reverse("search"), {"q": "SAMPLE"})
    assert signed_out.status_code == 302 and 'id="site-search"' not in signed_out.content.decode()
    assert 'id="empty"' in client.get(reverse("search")).content.decode()  # teaches when empty


def test_at_ui7_what_changed_and_hold_help(team: Team) -> None:
    """AT-UI7: changes since the person's last visit are listed from the change log with
    links; every HOLD reason shows its clearing sentence."""
    bid = _bid(team, "SAMPLE-B83A-2")
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_page", args=[bid.bid_id])
    first = client.get(url).content.decode()
    assert 'id="what-changed"' in first and "first time you open this bid" in first
    assert RecentView.objects.filter(user=team.estimator, bid=bid).count() == 1

    assert _accept(team, bid, 0).ok  # an approval
    ChangeEvent.objects.create(
        bid=bid,
        trigger=ChangeTrigger.ADDENDUM,
        detail="SAMPLE addendum 1",
        created_by=team.estimator,
    )
    second = client.get(url).content.decode()
    section = second[second.index('id="what-changed"') : second.index('id="late-decisions"')]
    assert "Approval:" in section and "New addendum or change:" in section
    assert section.count('class="change"') >= 2 and "Open it" in section
    changes = whatchanged_lines(team, bid)
    assert {c.kind for c in changes} >= {"Approval", "New addendum or change"}
    for change in changes:  # each line links to a page the person may open
        assert client.get(change.link.split("#")[0]).status_code == 200
    third = client.get(url).content.decode()
    assert "Nothing changed since" in third  # opening the page is not a change
    # Each person's last visit is their own.
    lead_first = _client(team.lead, team.lead_secret).get(url).content.decode()
    assert "first time you open this bid" in lead_first

    # Every HOLD reason shows its clearing sentence, a failing gate or QA check with no
    # reasons included.
    evaluation.register(
        Kind.GATE, "G-9", lambda b: TestResult(Outcome.FAILED), name="SAMPLE gate", holds=True
    )
    evaluation.register(
        Kind.QA, "QA-B83A", lambda b: TestResult(Outcome.FAILED), name="SAMPLE QA", holds=True
    )
    try:
        holds = evaluation.evaluate(bid).hold_reasons
        assert len(holds) >= 3 and all(h.clears.strip() for h in holds)
        body = client.get(url).content.decode()
        held = body[body.index('id="hold-reasons"') : body.index('id="plug-summary"')]
        assert held.count("To clear it:") == len(holds)
        for h in holds:
            assert h.clears in held
    finally:
        evaluation.unregister(Kind.GATE, "G-9")
        evaluation.unregister(Kind.QA, "QA-B83A")


def whatchanged_lines(team: Team, bid: Bid) -> tuple[whatchanged.Change, ...]:
    """The bid's changes over the last day, read without a new opening."""
    seen = RecentView.objects.get(user=team.estimator, bid=bid)
    return whatchanged.changes_since(bid, seen.last_opened - timedelta(days=1))
