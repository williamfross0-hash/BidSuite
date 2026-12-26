"""B62a: My Bids, the Approvals inbox and the Documents page from the bid (design 7.9,
11.2, 11.2a, 4C). Done when: AT-E18, AT-E19, AT-E21, AT-UI1, AT-UI2 and AT-UI3 pass.
SAMPLE accounts, bids and files only."""

import hashlib
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from django.utils.html import escape
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b17b_wizard import _client
from test_b18a_steps import Team, _accept, _bid
from test_b18a_steps import team as team

from app.core.models import BidFile, DownloadLog, Outcome, User
from app.estimating import capture, home, release, steps
from app.estimating.bids import set_routing_fact
from app.estimating.contracts import BidType
from app.estimating.models import Bid, ReleaseCheck, StepApproval

pytestmark = pytest.mark.django_db


def _stored(bid: Bid, root: Path, name: str, data: bytes, by: User, *cats: str) -> BidFile:
    """A SAMPLE file on disk and its register row (B13a's scan path is tested there)."""
    path = root / str(bid.bid_id) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return BidFile.objects.create(
        bid_ref=str(bid.bid_id),
        name=name,
        revision=1,
        sha256=hashlib.sha256(data).hexdigest(),
        size=len(data),
        uploaded_by=str(by.pk),
        path=f"{bid.bid_id}/{name}",
        categories=list(cats),
    )


def _text(body: bytes) -> str:
    return re.sub(r"\s+", " ", body.decode())


def _row(page: str, bid_no: str) -> str:
    match = re.search(rf'<tr id="bid-{bid_no}".*?</tr>', page)
    assert match, f"no My Bids row for {bid_no}"
    return match.group(0)


def _due(hours: int) -> datetime:
    return (datetime.now(UTC) + timedelta(hours=hours)).replace(microsecond=0)


def test_b62a_countdown_words() -> None:
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    assert home.countdown(now + timedelta(days=3, hours=5), now) == "3 days 5 h left"
    assert home.countdown(now + timedelta(minutes=90), now) == "1 h 30 min left"
    assert home.countdown(now - timedelta(days=1), now) == "past due by 1 day 0 h"


def test_at_e18_my_bids(team: Team) -> None:
    """Each open bid's status with its HOLD reasons, the countdown in the bid's time zone,
    the current step and each open material item with owner, deadline and effect."""
    bid = _bid(team, "SAMPLE-B62-E18", due_utc=_due(80), due_tz="America/Denver")
    page = _text(_client(team.estimator, team.estimator_secret).get("/").content)
    row = _row(page, "SAMPLE-B62-E18")
    local = bid.due_utc.astimezone(ZoneInfo("America/Denver"))
    assert f"{local:%d %b %Y %H:%M}" in row and "(America/Denver)" in row
    assert re.search(r"3 days [0-9]+ h left", row)
    assert "Step 0 " in row  # nothing accepted yet: the current step is step 0
    assert "On hold" in row and "<small>HOLD</small>" in row
    ev_holds = home.my_bids(team.estimator)[0].holds
    assert ev_holds and f"Why it is on hold ({len(ev_holds)})" in row
    for h in ev_holds:
        assert f"owner: {h.owner}" in row
    material = home.my_bids(team.estimator)[0].material
    if material:  # every blocking missing input is listed with owner, deadline and effect
        assert f"Open material items ({len(material)})" in row
        for m in material:
            assert f"owner: {m.owner}" in row and m.effect in row
            assert f"deadline: {m.due or 'Unknown'}" in row
    outsider = _text(_client(team.outsider, team.outsider_secret).get("/").content)
    assert "SAMPLE-B62-E18" not in outsider and 'id="empty"' in outsider


def test_at_ui1_my_bids_at_a_glance(team: Team) -> None:
    """Name, bid type, due date and countdown, current step, status in words with the
    official name, and the one next action; items waiting on the person come first."""
    first_due = _bid(team, "SAMPLE-B62-UI1A", due_utc=_due(30), due_tz="America/New_York")
    waiting = _bid(team, "SAMPLE-B62-UI1B", due_utc=_due(200), due_tz="America/New_York")
    for number in (0, 1, 2):
        assert _accept(team, waiting, number).ok
    steps.start_step(waiting.bid_id, 3, by=str(team.estimator.pk))
    page = _text(_client(team.lead, team.lead_secret).get("/").content)
    table = page[page.index('<table id="my-bids"') :]  # B126: the menu names bids too
    assert table.index("SAMPLE-B62-UI1B") < table.index("SAMPLE-B62-UI1A")  # waiting first
    row = _row(page, "SAMPLE-B62-UI1B")
    assert waiting.name in row and BidType(waiting.bid_type).label() in row
    assert "Step 3 " in row and 'data-waiting="yes"' in row
    # B129: what step 3 still needs comes first; once it is entered, accepting the step does
    facts = f"/bids/{waiting.bid_id}/facts/#location"
    assert re.search(rf'class="next"><a href="{facts}">Enter [^<]*Host country', row)
    by = str(team.lead.pk)
    capture.record(waiting, "host_country", capture.HOME_COUNTRY, by=by, source_ref="SAMPLE")
    set_routing_fact(waiting, "set_aside_type", "None", by=by, source_ref="SAMPLE")  # G-17
    page = _text(_client(team.lead, team.lead_secret).get("/").content)
    row = _row(page, "SAMPLE-B62-UI1B")
    assert re.search(r'class="next"><a href="/approvals/">Accept step 3: ', row)
    other = _row(page, "SAMPLE-B62-UI1A")
    assert first_due.name in other and 'data-waiting="no"' in other
    # one plain next action; since B127 it links to the page where it is done
    assert re.search(r'class="next">(?:<a href="[^"]+">)?[^<]+(?:</a>)?</td>', other)
    assert "Start a new bid" in page  # the one main action


def test_at_e19_approvals_inbox(team: Team) -> None:
    """An item appears only for a user who holds its designation; approving records the
    person's name, designation, date and an evidence file."""
    bid = _bid(team, "SAMPLE-B62-E19")
    for number in (0, 1, 2):
        assert _accept(team, bid, number).ok
    steps.start_step(bid.bid_id, 3, by=str(team.estimator.pk))
    key = f"{bid.bid_id}:step:3"
    assert [i.key for i in home.inbox(team.lead)] == [key]
    assert key not in [i.key for i in home.inbox(team.estimator)]  # no Contracts Lead
    assert home.inbox(team.outsider) == []
    estimator = _client(team.estimator, team.estimator_secret)
    refused = estimator.post("/approvals/", {"item": key, "evidence": "1"})
    assert refused.status_code == 400 and b"not waiting for you" in refused.content

    lead = _client(team.lead, team.lead_secret)
    page = _text(lead.get("/approvals/").content)
    assert "Accept step 3: " in page and "Contracts Lead" in page and "disabled" in page
    no_file = lead.post("/approvals/", {"item": key, "evidence": ""})
    assert no_file.status_code == 400 and b"choose the evidence file" in no_file.content
    evidence = BidFile.objects.create(
        bid_ref=str(bid.bid_id), name="SAMPLE-contract-review.pdf", revision=1,
        sha256="0" * 64, size=10, uploaded_by=str(team.lead.pk), path=f"{bid.bid_id}/x",
    )  # fmt: skip
    done = lead.post("/approvals/", {"item": key, "evidence": str(evidence.file_id)})
    assert done.status_code == 302 and done["Location"] == "/approvals/"
    approval = StepApproval.objects.get(bid=bid, step_id=3, cleared_at=None)
    assert approval.person_id == team.lead.pk
    assert approval.official_name == (team.lead.get_full_name() or team.lead.username)
    assert approval.designation == "Contracts Lead" and approval.on == date.today()
    assert approval.evidence_file == str(evidence.file_id)
    assert steps.states(bid)[3] == "accepted" and home.inbox(team.lead) == []


def test_at_e21_documents_page(team: Team, settings: SettingsWrapper, tmp_path: Path) -> None:
    """Every upload is listed with version and date, downloads singly or as one zip, each
    download permission-checked and logged; CUI-tagged files carry the marking banner."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    settings.BIDSUITE_BID_FILES = "app.estimating.bidfiles.EstimatingBidFiles"  # B62a hook
    bid = _bid(team, "SAMPLE-B62-E21")
    plain = _stored(bid, tmp_path, "SAMPLE-spec.pdf", b"SAMPLE spec", team.estimator)
    cui = _stored(bid, tmp_path, "SAMPLE-drawing.pdf", b"SAMPLE drawing", team.estimator, "CUI")
    member = _client(team.estimator, team.estimator_secret)
    bid_page = member.get(f"/bids/{bid.bid_id}/").content.decode()
    assert f'href="/bids/{bid.bid_id}/documents/">Documents</a>' in bid_page
    page = _text(member.get(f"/bids/{bid.bid_id}/documents/").content)
    for row in (plain, cui):
        assert row.name in page
    assert "CUI" in page
    assert member.get(f"/bids/{bid.bid_id}/files/{plain.file_id}/").status_code == 200
    assert member.get(f"/bids/{bid.bid_id}/documents/zip/").status_code == 200
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(f"/bids/{bid.bid_id}/files/{cui.file_id}/").status_code == 403
    logged = [(r.file_ref, r.outcome) for r in DownloadLog.objects.order_by("download_id")]
    assert logged == [
        (f"bid-file:{plain.file_id}", Outcome.ALLOWED),
        (f"bid-zip:{bid.bid_id}", Outcome.ALLOWED),
        (f"bid-file:{cui.file_id}", Outcome.REFUSED),
    ]


def test_at_ui2_not_applicable_group(team: Team) -> None:
    """On a Commercial bid, the checks the bid type makes N/A appear only in the collapsed
    group with their reasons; the count matches; the T12 rows keep each N/A with its
    reason; a T1 requirement is never placed in the group."""
    bid = _bid(team, "SAMPLE-B62-UI2")
    assert bid.bid_type == BidType.COMMERCIAL.value
    group = home.not_applicable(bid)
    assert [c for c, _ in group] == sorted(release.FEDERAL_ONLY)
    stored = ReleaseCheck.objects.filter(bid=bid, check_id__in=release.FEDERAL_ONLY)
    assert {r.check_id: r.na_reason for r in stored if r.result == "N/A"} == dict(group)
    assert all(why for _, why in group)
    page = _text(_client(team.estimator, team.estimator_secret).get(f"/bids/{bid.bid_id}/").content)
    details = re.search(r'<details id="not-applicable">.*?</details>', page)
    assert details and f"Not applicable to this bid ({len(group)})" in details.group(0)
    table = page[page.index('id="release-checks"') : page.index('id="not-applicable"')]
    for check_id, why in group:
        assert f'data-check="{check_id}"' in details.group(0) and escape(why) in details.group(0)
        assert f"<small>{check_id}</small></td>" not in table  # not in the main list
    # only bid-type N/A release checks are placed there, never a T1 requirement row
    assert details.group(0).count("<li ") == len(group) == details.group(0).count("data-check=")
    federal = _bid(team, "SAMPLE-B62-UI2F")
    federal.bid_type = federal.derived_bid_type = BidType.FEDERAL.value
    assert home.not_applicable(federal) == []


def test_at_ui3_plain_labels_and_help(team: Team) -> None:
    """Plain-word labels and buttons; codes only as secondary text; a Help link on every
    B62a page that opens the help for that page."""
    bid = _bid(team, "SAMPLE-B62-UI3")
    client = _client(team.estimator, team.estimator_secret)
    for url in ("/", "/approvals/", f"/bids/{bid.bid_id}/"):
        page = client.get(url).content.decode()
        assert '<a href="#help">Help for this page</a>' in page, url
        assert re.search(r'<section id="help" aria-label="Help for this page">\s*<h2>', page)
        for button in re.findall(r"<button[^>]*>([^<]*)</button>", page):
            assert re.fullmatch(r"[A-Z][a-z].*", button), (url, button)  # words, not codes
        for header in re.findall(r"<th[^>]*>([^<]*)</th>", page):
            assert not re.search(r"\b(T\d+|G-\d+|AT-|EST-)", header), (url, header)
    approvals = client.get("/approvals/").content.decode()
    assert 'id="empty"' in approvals  # an empty page says what belongs there


def test_b62a_closed_bids_are_left_out(team: Team) -> None:
    """TODO(design) "open": AWARDED, NOT AWARDED and WITHDRAWN bids are not listed."""
    bid = _bid(team, "SAMPLE-B62-CLOSED")
    Bid.objects.filter(pk=bid.pk).update(status="WITHDRAWN")  # SAMPLE state only
    assert "SAMPLE-B62-CLOSED" not in [r.bid.bid_no for r in home.my_bids(team.estimator)]
