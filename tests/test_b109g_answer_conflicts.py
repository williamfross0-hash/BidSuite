"""B109g: easy-to-miss answers changed in the program after the download and again in the
upload are shown side by side and the user picks one (design 8.7 "nothing is overwritten
silently", 8.4a.3 rule 7; ported from the standalone takeoff app, 8.8).

Done when: the download records each answer's fingerprint; an upload that changes an answer
BidSuite set after the download is an answer conflict that blocks accept until Keep program or
Use upload is chosen, and an answer only the upload changed is recorded as before
(test_answer_conflict_needs_a_choice); the review page shows and takes the choice
(test_review_page_answer_conflict).
SAMPLE workbooks and values only; nothing is real bid data.
"""

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b38a_workbook import _bid
from test_b39a_upload import _file
from test_b64c_answers import _edit_qa

from app.estimating.models import Bid
from app.exports.xlsx import read_workbook
from app.takeoff import checklist, workbook
from app.takeoff.importreview import PROGRAM, UPLOAD, ImportRefused, accept, compare
from app.takeoff.models import DetailLine, EasyAnswer

pytestmark = pytest.mark.django_db
KEY = "answer:MECH:EM-01"


def _held(bid: Bid, code: str) -> EasyAnswer:
    return EasyAnswer.objects.get(bid=bid, package="MECH", category_id=code)


def _setup(people: Team) -> tuple[Bid, DetailLine, bytes]:
    bid, run, _hidden = _bid(people)
    data = workbook.export_workbook(bid, "sample")
    assert read_workbook(data).meta["answer_prints"] == "1"
    checklist.answer(bid, "MECH", "EM-01", "TakenOff", by=people.manager, item_ids=[run.item_id])
    edited = _edit_qa(data, {("MECH", "EM-01"): ("NotShown", "SAMPLE M-101"),
                             ("MECH", "EM-02"): ("NotShown", "SAMPLE M-102")})  # fmt: skip
    return bid, run, edited


def test_answer_conflict_needs_a_choice(team: Team) -> None:  # noqa: F811
    bid, _run, edited = _setup(team)
    upload = _file(bid, team, edited)
    review = compare(bid, upload.file_id)
    assert [c.key for c in review.answer_conflicts] == [KEY]
    assert review.answer_conflicts[0].held.answer == "TakenOff"
    with pytest.raises(ImportRefused, match="MECH EM-01"):
        accept(bid, upload.file_id, by=team.manager, decisions={})
    accept(bid, upload.file_id, by=team.manager, decisions={KEY: PROGRAM})
    assert _held(bid, "EM-01").answer == "TakenOff"  # kept
    assert _held(bid, "EM-02").sheets_reviewed == "SAMPLE M-102"  # only the upload changed it

    again = _file(bid, team, edited)
    accept(bid, again.file_id, by=team.manager, decisions={KEY: UPLOAD})
    assert _held(bid, "EM-01").answer == "NotShown"


def test_review_page_answer_conflict(team: Team) -> None:  # noqa: F811
    bid, _run, edited = _setup(team)
    upload = _file(bid, team, edited)
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("takeoff_workbook_review", args=[bid.bid_id, upload.file_id])
    page = client.get(url).content.decode()
    assert f'data-answer="{KEY}"' in page and f'name="decide-{KEY}"' in page
    assert client.post(url, {}).status_code == 400
    assert client.post(url, {f"decide-{KEY}": UPLOAD}).status_code == 200
    assert _held(bid, "EM-01").answer == "NotShown"
