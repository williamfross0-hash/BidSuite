"""B19a: the register grid engine with the T2 document register and the T3 bid calendar
(design 7.4c T2 and T3, 11.6 grids, 11.1 download logging). SAMPLE data only.

Done when (B19 "Grids edit and export", T2 and T3 part): test_b19a_grids_edit_and_export.
"""

import csv
import io
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid

from app.core.contracts import Role
from app.core.models import BidFile, ChangeLog, DownloadLog, User
from app.estimating import grids, revision
from app.estimating.models import Bid, BidDeleteRefused, CalendarEvent, Document
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]

T2_HEADERS = [
    "Doc ID", "File Name", "Title", "Document Type", "Discipline", "Revision", "Issue Date",
    "Date Received", "Received From", "Precedence Rank", "Superseded By",
    "Changed By Addendum/SF 30", "Pages Reviewed", "Vector or Raster",
    "Readability/OCR Status", "Marking (None/FCI/CUI/Export-controlled)", "Notes",
]  # fmt: skip
T3_HEADERS = [
    "Event ID",
    "Event (Questions Due/Site Visit/Addenda Check/Quote Cutoff/Surety Request/"
    "Price Approval/Sign-off/Delivery)",
    "Controlling Source", "Due Date", "Due Time", "Time Zone", "Back-Scheduled From",
    "Lead Time (days)", "Owner", "Status", "Completed Date", "Evidence",
]  # fmt: skip


@pytest.fixture
def team() -> Team:
    return Team()


def _file(bid: Bid, name: str, by: User) -> BidFile:
    """A SAMPLE register row for a file (the scan and store path is B13a's, tested there)."""
    return BidFile.objects.create(
        bid_ref=str(bid.bid_id),
        name=name,
        revision=1,
        sha256=name.encode().hex().ljust(64, "0")[:64],
        size=10,
        uploaded_by=str(by.pk),
        path=f"{bid.bid_id}/sample",
    )


def _doc(bid: Bid, doc_id: str, attachment: BidFile, by: User, **extra: Any) -> Document:
    fields: dict[str, Any] = {"file_name": attachment.name, "date_received": date(2026, 11, 2),
                              "marking": "None", **extra}  # fmt: skip
    row = Document(bid=bid, doc_id=doc_id, attachment=attachment, created_by=by, **fields)
    row.save()
    return row


def _csv(response: Any) -> list[list[str]]:
    text = b"".join(response.streaming_content).decode()
    return list(csv.reader(io.StringIO(text)))


def test_b19a_grids_edit_and_export(team: Team, django_capture_on_commit_callbacks: Commit) -> None:
    """B19 Done when, T2 and T3: rows are added and edited on the grids, shown paged and
    sorted, and exported with the Word headers; each write is logged and bumps the bid's
    revision; each export is one download-log row."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B19A-1")
    drawings = _file(bid, "SAMPLE-drawings.pdf", team.estimator)
    addendum = _file(bid, "SAMPLE-addendum-1.pdf", team.estimator)
    client = _client(team.estimator, team.estimator_secret)
    docs = reverse("bid_grid", args=[bid.bid_id, "documents"])
    new_doc = reverse("bid_grid_new", args=[bid.bid_id, "documents"])
    assert (
        "Document register" in client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    )

    form = client.get(new_doc).content.decode()
    assert all(h in form for h in ("Doc ID", "Marking (None/FCI/CUI/Export-controlled)"))
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(new_doc, {"doc_id": "D-001", "attachment": drawings.file_id,
                                  "date_received": "2026-11-02", "marking": "CUI",
                                  "precedence_rank": "2", "title": "SAMPLE drawings"})  # fmt: skip
        assert r.status_code == 302 and r["Location"] == docs
        r = client.post(new_doc, {"doc_id": "A-001", "attachment": addendum.file_id,
                                  "date_received": "2026-11-05", "marking": "None",
                                  "document_type": "addendum"})  # fmt: skip
        assert r.status_code == 302
    d1 = Document.objects.get(bid=bid, doc_id="D-001")
    assert d1.file_name == "SAMPLE-drawings.pdf" and d1.sha256 == drawings.sha256
    assert d1.precedence_rank == 2 and d1.precedence_rank_m == Marker.NONE
    a1 = Document.objects.get(bid=bid, doc_id="A-001")
    assert a1.precedence_rank is None and a1.precedence_rank_m == Marker.UNKNOWN

    edit = reverse("bid_grid_row", args=[bid.bid_id, "documents", "D-001"])
    assert 'value="D-001" readonly' in client.get(edit).content.decode()
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(edit, {"doc_id": "CHANGED", "attachment": drawings.file_id,
                               "date_received": "2026-11-02", "marking": "CUI",
                               "precedence_rank": "", "changed_by_addendum": "A-001",
                               "title": "SAMPLE drawings"})  # fmt: skip
        assert r.status_code == 302
    d1 = Document.objects.get(bid=bid, doc_id="D-001")  # the ID never changes
    assert d1.changed_by_addendum == "A-001" and d1.precedence_rank_m == Marker.UNKNOWN
    assert d1.updated_by == team.estimator
    assert not Document.objects.filter(bid=bid, doc_id="CHANGED").exists()
    assert revision.bid_of(d1) == bid.bid_id  # grid writes bump the bid revision (B18b)
    assert ChangeLog.objects.filter(
        bid_id=str(bid.bid_id), record_type="estimating.Document", field="changed_by_addendum",
        new="A-001",
    ).exists()  # fmt: skip

    page = client.get(docs, {"sort": "-doc_id"}).content.decode()
    assert page.index("D-001") < page.index("A-001") and "2 rows" in page
    page = client.get(docs, {"f_document_type": "adden"}).content.decode()
    assert "A-001" in page and "SAMPLE-drawings.pdf" not in page

    # T3: an event back-scheduled from another, with a lead time, owner and evidence.
    new_event = reverse("bid_grid_new", args=[bid.bid_id, "calendar"])
    assert f'value="{bid.due_tz}"' in client.get(new_event).content.decode()
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(new_event, {"event_id": "E-01", "event": "Price Approval",
                                    "due_date": "2026-12-01", "due_time": "14:00",
                                    "due_tz": "America/New_York"})  # fmt: skip
        assert r.status_code == 302
        r = client.post(new_event, {"event_id": "E-02", "event": "Quote Cutoff",
                                    "due_tz": "America/New_York", "back_scheduled_from": "E-01",
                                    "lead_days": "3", "owner": team.lead.pk,
                                    "evidence": drawings.file_id,
                                    "controlling_source": "D-001 p. 3"})  # fmt: skip
        assert r.status_code == 302
    e2 = CalendarEvent.objects.get(bid=bid, event_id="E-02")
    lead: Tracked = getattr(e2, "lead_days")  # noqa: B009 (mypy does not see the property)
    assert lead.value == 3 and lead.marker == Marker.NONE and e2.owner == team.lead
    e1 = CalendarEvent.objects.get(bid=bid, event_id="E-01")
    e1_lead: Tracked = getattr(e1, "lead_days")  # noqa: B009 (mypy does not see the property)
    assert e1_lead.value is None and e1_lead.marker == Marker.UNKNOWN  # Unknown, never 0

    # Exports: Word headers in Word order, no system columns, every row, logged.
    with django_capture_on_commit_callbacks(execute=True):
        r = client.get(reverse("bid_grid_export", args=[bid.bid_id, "documents"]))
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    assert r["Content-Disposition"] == 'attachment; filename="SAMPLE-B19A-1_T2_documents.csv"'
    lines = _csv(r)
    assert lines[0] == T2_HEADERS and [line[0] for line in lines[1:]] == ["A-001", "D-001"]
    d1_line = lines[2]
    assert d1_line[9] == "Unknown" and d1_line[11] == "A-001" and d1_line[15] == "CUI"
    assert drawings.sha256 not in ",".join(d1_line)
    log = DownloadLog.objects.get(file_ref=f"grid:T2:{bid.bid_id}")
    assert log.outcome == "Allowed" and log.person == str(team.estimator.pk)

    with django_capture_on_commit_callbacks(execute=True):
        r = client.get(reverse("bid_grid_export", args=[bid.bid_id, "calendar"]))
    lines = _csv(r)
    assert lines[0] == T3_HEADERS
    assert lines[1][:8] == ["E-01", "Price Approval", "", "2026-12-01", "14:00:00",
                            "America/New_York", "", "Unknown"]  # fmt: skip
    assert lines[2][6:9] == ["E-01", "3", team.lead.username]
    assert lines[2][11] == "SAMPLE-drawings.pdf (revision 1)"


def test_b19a_grid_refusals(team: Team) -> None:
    """Each refused value names its column; nothing is saved."""
    bid = _bid(team, "SAMPLE-B19A-2")
    other = _bid(team, "SAMPLE-B19A-3")
    mine, theirs = (
        _file(bid, "SAMPLE-spec.pdf", team.estimator),
        _file(other, "x.pdf", team.estimator),
    )
    outsider, _ = _account("b19-outsider")
    t2, t3 = grids.GRIDS["documents"], grids.GRIDS["calendar"]
    _doc(bid, "D-001", mine, team.estimator)

    def refused(grid: grids.Grid, data: dict[str, Any]) -> dict[str, str]:
        with pytest.raises(grids.GridInputError) as exc:
            grids.save_row(grid, bid, team.estimator, {k: str(v) for k, v in data.items()})
        return exc.value.errors

    good = {"doc_id": "D-002", "attachment": mine.file_id, "date_received": "2026-11-03",
            "marking": "FCI"}  # fmt: skip
    assert refused(t2, {**good, "doc_id": "D-001"}) == {
        "doc_id": "D-001 is already used on this bid"
    }
    assert refused(t2, {**good, "marking": ""}) == {"marking": "required"}  # no default (7.4c)
    assert "marking" in refused(t2, {**good, "marking": "Secret"})
    assert "attachment" in refused(t2, {**good, "attachment": theirs.file_id})
    assert "superseded_by" in refused(t2, {**good, "superseded_by": "D-404"})
    assert "superseded_by" in refused(t2, {**good, "superseded_by": "D-002"})  # itself
    assert "precedence_rank" in refused(t2, {**good, "precedence_rank": "0"})
    assert "date_received" in refused(t2, {**good, "date_received": ""})
    ev = {"event_id": "E-1", "event": "Site Visit", "due_tz": "America/Chicago"}
    assert "event" in refused(t3, {**ev, "event": "Protest deadline"})  # not a Word value
    assert "due_tz" in refused(t3, {**ev, "due_tz": "Mars/Base"})
    assert "lead_days" in refused(t3, {**ev, "lead_days": "0"})
    assert "lead_days" in refused(t3, {**ev, "lead_days": "2.5"})
    assert "owner" in refused(t3, {**ev, "owner": outsider.pk})
    assert "due_date" in refused(t3, {**ev, "due_date": "12/01/2026"})
    assert Document.objects.filter(bid=bid).count() == 1
    assert not CalendarEvent.objects.filter(bid=bid).exists()

    client = _client(team.estimator, team.estimator_secret)
    r = client.post(
        reverse("bid_grid_new", args=[bid.bid_id, "calendar"]), {**ev, "due_tz": "Mars/Base"}
    )
    assert r.status_code == 400 and "not an IANA time zone name" in r.content.decode()


def test_b19a_database_rules(team: Team) -> None:
    """The 7.4c CHECKs and composite keys hold below the grid; rows are never deleted."""
    bid = _bid(team, "SAMPLE-B19A-4")
    other = _bid(team, "SAMPLE-B19A-5")
    f = _file(bid, "SAMPLE-plans.pdf", team.estimator)
    d1 = _doc(bid, "D-001", f, team.estimator)
    _doc(other, "D-009", _file(other, "SAMPLE-other.pdf", team.estimator), team.estimator)
    with pytest.raises(ValueError, match="another bid"):
        _doc(other, "D-002", f, team.estimator)
    cases: list[dict[str, Any]] = [
        {"superseded_by": "D-009"},  # a Doc ID of another bid
        {"marking": ""},  # no default (7.4c note)
        {"vector_or_raster": "Pixel"},
        {"precedence_rank": None, "precedence_rank_m": Marker.NONE},
    ]
    for i, case in enumerate(cases):
        with pytest.raises(IntegrityError), transaction.atomic():
            # B81a: a fresh file per case, since a second row for an identical file is refused
            _doc(
                bid,
                f"D-1{i}",
                _file(bid, f"SAMPLE-case-{i}.pdf", team.estimator),
                team.estimator,
                **case,
            )
    bads: list[dict[str, Any]] = [
        {"lead_days": Tracked(Decimal("1.5"), Marker.NONE)},
        {"event": "Protest"},
        {"due_tz": ""},
        {"back_scheduled_from": "E-404"},
    ]
    for bad in bads:
        with pytest.raises(IntegrityError), transaction.atomic():
            row = CalendarEvent(bid=bid, event_id="E-X", event="Delivery", due_tz="UTC",
                                created_by=team.estimator)  # fmt: skip
            setattr(row, "lead_days", Tracked.unknown("SAMPLE"))  # noqa: B010
            for k, v in bad.items():
                setattr(row, k, v)
            row.save()
    with pytest.raises(BidDeleteRefused):
        d1.delete()
    assert Document.objects.filter(bid=bid).count() == 1


@pytest.mark.parametrize("who", ["outsider", "admin", "signed_out"])
def test_b19a_only_the_bid_team_opens_grids(team: Team, who: str) -> None:
    bid = _bid(team, f"SAMPLE-B19A-{who}")

    if who == "outsider":
        user, secret = _account("b19-outsider")
        client = _client(user, secret)
    elif who == "admin":
        user, secret = _account("b19-admin2", role=Role.ADMINISTRATOR)
        client = _client(user, secret)
    else:
        client = Client()
    for name in ("bid_grid", "bid_grid_new", "bid_grid_export"):
        r = client.get(reverse(name, args=[bid.bid_id, "documents"]))
        assert r.status_code == (302 if who == "signed_out" else 403)
    assert client.get(reverse("bid_grid", args=[bid.bid_id, "nope"])).status_code == 404
    log = DownloadLog.objects.get(file_ref=f"grid:T2:{bid.bid_id}")
    assert log.outcome == "Refused"


def test_b19a_paging_sorting_filtering_in_the_database(team: Team) -> None:
    """11.6: grids page, sort and filter in the database, with a fixed number of queries
    whatever the row count; exports carry every filtered row and quote formulas."""
    bid = _bid(team, "SAMPLE-B19A-6")
    f = _file(bid, "SAMPLE-bulk.pdf", team.estimator)
    Document.objects.bulk_create(  # tests only (app code never bulk-writes, B12a)
        Document(
            bid=bid,
            doc_id=f"D-{n:03d}",
            file_name=f"SAMPLE-{n}.pdf",
            title="=SAMPLE()" if n == 7 else ("pump" if n % 2 else "valve"),
            date_received=date(2026, 11, 1),
            marking="None",
            attachment=f,
            sha256=f.sha256,
            created_by=team.estimator,
        )  # fmt: skip
        for n in range(1, 121)
    )
    t2 = grids.GRIDS["documents"]
    with CaptureQueriesContext(connection) as small:
        list(grids.page(t2, bid, {"page": "1"}))
    with CaptureQueriesContext(connection) as large:
        p = grids.page(t2, bid, {"page": "3", "sort": "-doc_id", "f_title": "PUMP"})
        got = [row.doc_id for row in p]
    assert len(large.captured_queries) == len(small.captured_queries) <= 3
    assert p.paginator.count == 59 and p.paginator.num_pages == 2  # 60 odd rows minus D-007
    assert got == [f"D-{n:03d}" for n in range(119, 0, -2) if n != 7][:59][50:]  # page 2 → last
    lines = list(grids.export_lines(t2, bid, {"f_title": "SAMPLE()"}))
    assert len(lines) == 2 and lines[1][2] == "'=SAMPLE()"
