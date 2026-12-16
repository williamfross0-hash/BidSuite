"""B83b: autosave, drafts and undo (design 11.2a "Autosave and undo", 6.3 user_draft, 11.6
Concurrent editing). SAMPLE data only.

Done when: test_at_ui8_autosave_and_undo and test_at_ui12_drafts_and_undo.
"""

import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b24_reconcile import _approval, _bid_with_estimate
from test_b24b_bidform_grid import GOOD

from app.core import drafts
from app.core.models import AuditEvent, ChangeLog, UserDraft
from app.estimating import grids, reconcile
from app.estimating.models import Bid, BidformLine, CalendarEvent

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]
EVENT = {"event_id": "E-01", "event": "Site Visit", "due_tz": "America/Chicago"}


def _grid(bid: Bid, key: str = "calendar") -> str:
    return reverse("bid_grid", args=[bid.bid_id, key])


def _version(client: Client, bid: Bid, row: str, key: str = "calendar") -> str:
    page = client.get(_grid(bid, key)).content.decode()
    found = re.search(rf'data-row="{re.escape(row)}" data-version="(\d*)"', page)
    assert found is not None
    return found.group(1)


def _form_version(client: Client, url: str) -> str:
    found = re.search(r'name="row_version" value="(\d*)"', client.get(url).content.decode())
    assert found is not None
    return found.group(1)


def _values(row: Any, key: str = "calendar") -> dict[str, str]:
    grid = grids.GRIDS[key]
    return {c.name: grids.raw(row, c) for c in grid.columns if c.kind != "formula"}


def _event(bid: Bid) -> CalendarEvent:
    return CalendarEvent.objects.get(bid=bid, event_id="E-01")


def _bid_with_event(team: Team, client: Client, bid_no: str, commit: Commit) -> Bid:
    with commit(execute=True):
        bid = _bid_with_estimate(team, bid_no)
        r = client.post(reverse("bid_grid_new", args=[bid.bid_id, "calendar"]), EVENT)
    assert r.status_code == 302
    return bid


def test_at_ui8_autosave_and_undo(team: Team, django_capture_on_commit_callbacks: Commit) -> None:
    """AT-UI8 (11.2a): a grid cell is saved without a Save button as an ordinary save checked
    against its row version; a form draft is kept without a button; Undo writes a new logged
    change and removes no log entry; approvals, status changes, sent messages and issued Item
    IDs are never undoable, and adding a row is not remembered for Undo."""
    client = _client(team.estimator, team.estimator_secret)
    bid = _bid_with_event(team, client, "SAMPLE-B83B-1", django_capture_on_commit_callbacks)
    page = client.get(_grid(bid)).content.decode()
    assert 'id="undo"' not in page  # the add is not undoable (no row is ever deleted)
    assert 'data-col="controlling_source"' in page and 'data-col="event_id"' not in page
    cell = reverse("bid_grid_cell", args=[bid.bid_id, "calendar"])

    # A cell: leaving it saves it (the page's script posts it); no Save button.
    v1 = _version(client, bid, "E-01")
    r = client.post(cell, {"row": "E-01", "column": "controlling_source",
                           "value": "SAMPLE RFP p. 2", "row_version": v1})  # fmt: skip
    assert r.status_code == 200 and r.json()["text"] == "SAMPLE RFP p. 2"
    assert _event(bid).controlling_source == "SAMPLE RFP p. 2"
    v2 = r.json()["version"]
    assert int(v2) > int(v1)
    # The same cell saved again from the old version: refused, conflict screen, no overwrite.
    r = client.post(cell, {"row": "E-01", "column": "controlling_source",
                           "value": "SAMPLE overwrite", "row_version": v1})  # fmt: skip
    assert r.status_code == 409 and "Keep mine" in r.content.decode()
    assert _event(bid).controlling_source == "SAMPLE RFP p. 2"
    r = client.post(cell, {"row": "E-01", "column": "lead_days", "value": "0",
                           "row_version": v2})  # fmt: skip
    assert r.status_code == 400 and "Lead Time (days)" in r.json()["error"]
    r = client.post(cell, {"row": "E-01", "column": "event_id", "value": "E-99",
                           "row_version": v2})  # fmt: skip
    assert r.status_code == 400  # an issued ID is never typed over

    # A form draft is saved by the page's script while the person types (no button).
    edit = reverse("bid_grid_row", args=[bid.bid_id, "calendar", "E-01"])
    form = client.get(edit).content.decode()
    assert "data-draft=" in form and 'id="draft-status"' in form
    r = client.post(reverse("bid_grid_draft", args=[bid.bid_id, "calendar"]),
                    {**_values(_event(bid)), "row": "E-01", "row_version": v2,
                     "status": "SAMPLE draft status"})  # fmt: skip
    assert r.json()["status"] == "Draft saved"
    form = client.get(edit).content.decode()
    assert 'value="SAMPLE draft status"' in form and "Draft saved" in form
    data = {**_values(_event(bid)), "status": "SAMPLE draft status", "row_version": v2}
    assert client.post(edit, data).status_code == 302
    assert _event(bid).status == "SAMPLE draft status"
    assert not UserDraft.objects.exists()  # kept until saved

    # Undo: the last save first, each a new logged change; no log row is removed.
    logged = set(ChangeLog.objects.values_list("change_id", flat=True))
    page = client.get(_grid(bid)).content.decode()
    assert 'id="undo"' in page and "Bid calendar, row E-01" in page
    r = client.post(reverse("undo"), follow=True)
    assert "Undone: Bid calendar, row E-01" in r.content.decode()
    assert _event(bid).status == "" and _event(bid).controlling_source == "SAMPLE RFP p. 2"
    after = set(ChangeLog.objects.values_list("change_id", flat=True))
    assert logged < after  # new rows, none removed
    undo_rows = ChangeLog.objects.filter(change_id__in=after - logged)
    assert {r.reason for r in undo_rows} == {"Undo of Bid calendar, row E-01"}
    assert client.post(reverse("undo")).status_code == 302
    assert _event(bid).controlling_source == ""
    assert logged <= set(ChangeLog.objects.values_list("change_id", flat=True))
    r = client.post(reverse("undo"), {"next": _grid(bid)}, follow=True)  # nothing left
    assert "nothing of yours to undo" in r.content.decode()

    # Approvals, status changes, sent messages and issued Item IDs are never remembered.
    session = client.session
    for label in drafts.NEVER_UNDONE:
        with pytest.raises(drafts.NotUndoable):
            drafts.remember(session, drafts.UndoEntry(label, str(bid.bid_id), "calendar", "x", "x"))
    assert {"core.Item", "estimating.StepApproval", "estimating.BidMessage"} <= drafts.NEVER_UNDONE


def test_at_ui12_drafts_and_undo(team: Team, django_capture_on_commit_callbacks: Commit) -> None:
    """AT-UI12 (11.2a, 6.3): a form draft changes no record, gate, status or log until Save,
    and Save runs the normal checks; a draft whose record changed meanwhile opens the conflict
    screen; undo writes a new logged change and never restores a cleared approval."""
    client = _client(team.estimator, team.estimator_secret)
    other = _client(team.lead, team.lead_secret)  # another person on the bid team
    bid = _bid_with_event(team, client, "SAMPLE-B83B-2", django_capture_on_commit_callbacks)
    draft_url = reverse("bid_grid_draft", args=[bid.bid_id, "calendar"])
    new = reverse("bid_grid_new", args=[bid.bid_id, "calendar"])
    edit = reverse("bid_grid_row", args=[bid.bid_id, "calendar", "E-01"])

    # Drafts change nothing: no record, no log, no status.
    before = (ChangeLog.objects.count(), AuditEvent.objects.count())
    status = bid.versions.order_by("-seq").first().status  # type: ignore[union-attr]
    base = _form_version(client, edit)
    r = client.post(draft_url, {**_values(_event(bid)), "row": "E-01", "row_version": base,
                                 "status": "SAMPLE typed, not saved"})  # fmt: skip
    assert r.status_code == 200
    r = client.post(draft_url, {"row": "", "event_id": "E-02", "event": "Not an event",
                                "due_tz": "America/Chicago"})  # fmt: skip
    assert r.status_code == 200 and UserDraft.objects.count() == 2
    assert (ChangeLog.objects.count(), AuditEvent.objects.count()) == before
    assert _event(bid).status == "" and not CalendarEvent.objects.filter(event_id="E-02").exists()
    assert bid.versions.order_by("-seq").first().status == status  # type: ignore[union-attr]

    # Save runs the normal checks: the new row's draft is refused and kept, then fixed.
    form = client.get(new).content.decode()
    assert 'value="E-02"' in form and "Discard my draft" in form
    r = client.post(new, {"event_id": "E-02", "event": "Not an event", "due_tz": "America/Chicago"})
    assert r.status_code == 400 and UserDraft.objects.filter(record_key="").exists()
    r = client.post(new, {"event_id": "E-02", "event": "Site Visit", "due_tz": "America/Chicago"})
    assert r.status_code == 302 and not UserDraft.objects.filter(record_key="").exists()

    # Someone else saves E-01: the estimator's draft opens the conflict screen.
    other_data = {**_values(_event(bid)), "status": "SAMPLE saved by the lead"}
    other_data["row_version"] = _form_version(other, edit)
    assert other.post(edit, other_data).status_code == 302
    r = client.get(edit)
    page = r.content.decode()
    assert r.status_code == 409 and "Saved now" in page and "Yours" in page
    assert "SAMPLE saved by the lead" in page and "SAMPLE typed, not saved" in page
    assert _event(bid).status == "SAMPLE saved by the lead"  # nothing overwritten
    keep = re.search(r'name="row_version" value="(\d*)"', page)
    assert keep is not None and keep.group(1) == drafts.row_version(_event(bid))
    r = client.post(draft_url, {"row": "E-01", "action": "discard"})
    assert r.status_code == 302 and r["Location"] == edit
    assert not UserDraft.objects.exists()
    assert "SAMPLE saved by the lead" in client.get(edit).content.decode()

    # A form saved over a newer version is refused the same way (no silent overwrite).
    stale = {**_values(_event(bid)), "status": "SAMPLE stale", "row_version": base}
    assert client.post(edit, stale).status_code == 409
    assert _event(bid).status == "SAMPLE saved by the lead"

    # Undo after someone else's later save: the conflict screen, not an overwrite.
    mine = {**_values(_event(bid)), "status": "SAMPLE mine"}
    mine["row_version"] = drafts.row_version(_event(bid))
    assert client.post(edit, mine).status_code == 302
    theirs = {**_values(_event(bid)), "status": "SAMPLE theirs"}
    theirs["row_version"] = drafts.row_version(_event(bid))
    assert other.post(edit, theirs).status_code == 302
    r = client.post(reverse("undo"))
    assert r.status_code == 409 and _event(bid).status == "SAMPLE theirs"

    # Undo never restores an approval that a save cleared (T10, 7.7 step 5).
    bidform = reverse("bid_grid_new", args=[bid.bid_id, "bidform"])
    with django_capture_on_commit_callbacks(execute=True):
        assert (
            client.post(bidform, {"bid_line": "0001", **GOOD, "owner_qty": "3"}).status_code == 302
        )
    reconcile.approve_difference(
        bid.bid_id, "0001", "BuyerRounding", "SAMPLE buyer rounds to the cent",
        _approval(team.pricing),
    )  # fmt: skip
    line = BidformLine.objects.get(bid=bid, bid_line="0001")
    assert line.explanation_approval is not None
    line_url = reverse("bid_grid_row", args=[bid.bid_id, "bidform", "0001"])
    data = {**_values(line, "bidform"), "description": "SAMPLE changed after approval"}
    data["row_version"] = _form_version(client, line_url)
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post(line_url, data).status_code == 302
    line = BidformLine.objects.get(pk=line.pk)
    assert line.explanation_approval is None and line.explanation == ""  # the save cleared it
    logged = set(ChangeLog.objects.values_list("change_id", flat=True))
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(reverse("undo"), follow=True)
    assert "Undone: Bid-form reconciliation, row 0001" in r.content.decode()
    line = BidformLine.objects.get(pk=line.pk)
    assert line.description == GOOD["description"]  # the field came back
    assert line.explanation_approval is None and line.explanation == ""  # the approval did not
    after = set(ChangeLog.objects.values_list("change_id", flat=True))
    assert logged < after
    assert ChangeLog.objects.filter(
        change_id__in=after - logged, reason="Undo of Bid-form reconciliation, row 0001"
    ).exists()
