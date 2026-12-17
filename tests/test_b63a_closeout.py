"""Block B63a: step 10 closeout records and gate G-8 (design 4D.4 F, 4D.5 G-8, 7.4e,
4D.6). SAMPLE data only."""

from datetime import UTC, date, datetime

import pytest
from django.core import mail
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b58a_regulatory import _baseline, _verify
from test_b61b_phases import _submitted
from test_b62b_deadlines import _smtp_on

from app.estimating import closeout, postgates, regulatory
from app.estimating.acceptance import Outcome
from app.estimating.closeout import CloseoutRefused, DeadlineIn
from app.estimating.models import CloseoutDeadline, CloseoutRecord, DeadlineNotice, Lesson
from app.rules.contracts import Marker
from app.rules.status import BidStatus

pytestmark = pytest.mark.django_db

DUE = datetime(2027, 5, 3, 21, 0, tzinfo=UTC)  # SAMPLE


def _dates(owner: object, **checks: object) -> dict[str, DeadlineIn]:
    return {
        kind: DeadlineIn(due=DUE, owner=owner, check=checks.get(kind))  # type: ignore[arg-type]
        for kind in closeout.REQUIRED_KINDS
    }


def test_at_c8_closeout_deadlines(team: Team) -> None:
    """AT-C8: an unverified day count shows Not verified and notifies the owner and the
    Contracts Lead; nothing is blocked (G-8)."""
    _smtp_on()
    for person, address in ((team.estimator, "est@example.test"), (team.lead, "cl@example.test")):
        person.email = address
        person.save()
    bid, notice = _submitted(team, "SAMPLE-B63A-C8")
    _baseline(bid, team)
    check = regulatory.add_check(bid, "DayCount", "SAMPLE protest day count", by=team.lead)
    _verify(check, team)

    record = closeout.record_result(
        bid, "NOT AWARDED", notice_file_id=str(notice.file_id), by=team.manager,
        dates=_dates(team.estimator, Protest=check),
    )  # fmt: skip
    bid.refresh_from_db()
    assert bid.status == BidStatus.NOT_AWARDED.value  # nothing blocked
    assert record.result_doc_id == str(notice.file_id)

    rows = {row.kind: row for row in CloseoutDeadline.objects.filter(bid=bid)}
    assert closeout.day_count(rows["Protest"])[0] is Marker.NONE
    for kind in ("MistakeClaim", "Withdrawal"):
        assert closeout.day_count(rows[kind])[0] is Marker.NOT_VERIFIED
    shown = postgates.g8(bid)  # B100: the gate list shows G-8 Not verified, holding nothing
    assert shown.outcome is Outcome.NOT_VERIFIED
    assert set(shown.reasons) == {"MistakeClaim: day count Not verified",
                                  "Withdrawal: day count Not verified"}  # fmt: skip
    made = DeadlineNotice.objects.filter(bid=bid, point="not verified")
    assert {(n.event_id, n.recipient_id) for n in made} == {
        (f"closeout:{k}", p.pk)
        for k in ("MistakeClaim", "Withdrawal")
        for p in (team.estimator, team.lead)
    }
    assert all("Not verified" in n.text and n.email == "sent" for n in made)
    assert len(mail.outbox) == 4
    assert closeout.notify(rows["Withdrawal"]) == []  # once only

    client = _client(team.estimator, team.estimator_secret)
    page = client.get(f"/bids/{bid.bid_id}/closeout/").content.decode()
    assert 'id="deadline-Withdrawal"' in page and "<strong>Not verified</strong>" in page


def test_at_e23_closeout_records(team: Team) -> None:
    """AT-E23: a validity extension is refused unless its approver holds an authorized
    designation; a lesson without an owner is refused; recording the result with a closeout
    deadline that has no regulatory_check shows that day count Not verified."""
    bid, notice = _submitted(team, "SAMPLE-B63A-E23")
    with pytest.raises(CloseoutRefused, match="Mistake-claim deadline"):
        closeout.record_result(bid, "AWARDED", notice_file_id=str(notice.file_id),
                               by=team.manager, dates={"Protest": DeadlineIn(due=DUE)})  # fmt: skip
    closeout.record_result(
        bid, "AWARDED", notice_file_id=str(notice.file_id), by=team.manager,
        dates=_dates(None) | {"Withdrawal": DeadlineIn(due=None)},
    )  # fmt: skip
    assert CloseoutRecord.objects.get(bid=bid).result == "AWARDED"
    unknown = CloseoutDeadline.objects.get(bid=bid, kind="Withdrawal")
    assert (unknown.due, unknown.due_m) == (None, "Unknown")
    for row in CloseoutDeadline.objects.filter(bid=bid):
        assert closeout.day_count(row) == (Marker.NOT_VERIFIED, closeout.day_count(row)[1])
        assert closeout.day_count(row)[1].startswith("Not verified")
    with pytest.raises(CloseoutRefused, match="already recorded"):
        closeout.record_result(bid, "AWARDED", notice_file_id=str(notice.file_id),
                               by=team.manager, dates=_dates(None))  # fmt: skip

    with pytest.raises(CloseoutRefused, match="authorized designation"):
        closeout.record_extension(bid, requested=date(2027, 5, 1), new_expiry=date(2027, 6, 1),
                                  aligned=True, by=team.manager)  # fmt: skip
    ext = closeout.record_extension(bid, requested=date(2027, 5, 1),
                                    new_expiry=date(2027, 6, 1), aligned=False,
                                    by=team.official)  # fmt: skip
    assert ext.approver == team.official

    with pytest.raises(CloseoutRefused, match="owner"):
        closeout.add_lesson(bid, "L1", "SAMPLE lesson", owner=None, by=team.manager)
    closeout.add_lesson(bid, "L1", "SAMPLE lesson", owner=team.estimator, by=team.manager)
    assert Lesson.objects.get(bid=bid, lesson_id="L1").owner == team.estimator
    with pytest.raises(CloseoutRefused, match="bid team"):
        closeout.add_lesson(bid, "L2", "SAMPLE", owner=team.estimator, by=team.outsider)
    closeout.record_debrief(bid, by=team.manager, offered=True, requested=True,
                            held=date(2027, 5, 10), notes="SAMPLE debrief")  # fmt: skip
    assert CloseoutRecord.objects.get(bid=bid).debrief_held_date == date(2027, 5, 10)


def test_b63a_closeout_page(team: Team) -> None:
    """The page records the result, refuses an ownerless lesson beside the form (400) and
    keeps outsiders out."""
    bid, notice = _submitted(team, "SAMPLE-B63A-PG")
    client = _client(team.estimator, team.estimator_secret)
    url = f"/bids/{bid.bid_id}/closeout/"
    form = {"form": "result", "result": "NOT AWARDED", "notice": str(notice.file_id)}
    form |= {f"{k}_due": "2027-05-03T14:00" for k in closeout.REQUIRED_KINDS}
    assert client.post(url, form).status_code == 200
    assert CloseoutRecord.objects.get(bid=bid).result == "NOT AWARDED"
    row = CloseoutDeadline.objects.get(bid=bid, kind="Protest")
    assert closeout.local(row.due, bid.due_tz) == "2027-05-03 14:00"
    refused = client.post(url, {"form": "lesson", "lesson_id": "L1", "lesson": "SAMPLE"})
    assert refused.status_code == 400 and "needs an owner" in refused.content.decode()
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(url).status_code in (403, 404)
