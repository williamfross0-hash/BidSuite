"""B81a: program checks that need no AI (design 7.8a): addendum and duplicate detection on
upload (AT-E39) and quote validity (AT-E40). SAMPLE data only: synthetic PDFs made by
WeasyPrint, SAMPLE accounts and quotes; no AI call.

Done when: test_at_e39_addendum_and_duplicate_detection and test_at_e40_quote_validity
pass (+ test_b81a_decisions_need_the_bid_coordinator).
"""

import hashlib
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings
from django.utils import timezone
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b22_quotes import _quote
from test_b34_takeoff import _pdf, team  # noqa: F401

from app.ai.models import AiOffer
from app.core.models import BidFile
from app.estimating import grids, missing, quotevalidity, releaseterms, uploadchecks
from app.estimating.models import Bid, DeadlineNotice, Document, UploadCheck
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

Capture = Callable[..., Any]
SPECS = _pdf(["SAMPLE PROJECT MANUAL\nSAMPLE SPECIFICATIONS"])


def _upload(bid: Bid, name: str, data: bytes, people: Team, capture: Capture) -> BidFile:
    """A SAMPLE upload as B13a stores it (next revision of its name, earlier superseded);
    the 7.8a check runs when the upload commits."""
    sha = hashlib.sha256(data).hexdigest()
    folder = Path(settings.BIDSUITE_FILES_ROOT) / str(bid.bid_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / sha).write_bytes(data)
    earlier = list(BidFile.objects.filter(bid_ref=str(bid.bid_id), name=name))
    for row in earlier:
        row.superseded = True
        row.save(update_fields=["superseded"])
    with capture(execute=True):
        return BidFile.objects.create(
            bid_ref=str(bid.bid_id), name=name, revision=len(earlier) + 1, sha256=sha,
            size=len(data), uploaded_by=str(people.estimator.pk), path=f"{bid.bid_id}/{sha}",
        )  # fmt: skip


def _register(bid: Bid, doc_id: str, file: BidFile, people: Team) -> Document:
    row = Document(bid=bid, doc_id=doc_id, file_name=file.name, title="SAMPLE Specifications",
                   document_type="Specifications", date_received=date(2026, 11, 2),
                   marking="None", attachment=file, sha256=file.sha256,
                   created_by=people.manager)  # fmt: skip
    row.save()
    return row


def _check(file: BidFile) -> UploadCheck | None:
    return UploadCheck.objects.filter(file=file).first()


@pytest.mark.django_db
def test_at_e39_addendum_and_duplicate_detection(
    team: Team,  # noqa: F811
    django_capture_on_commit_callbacks: Capture,
) -> None:
    """AT-E39: an identical file is shown as a duplicate and not registered twice; a file
    naming an addendum, amendment or SF 30, or a new revision of a registered document, is
    proposed as such and offers EST-13; nothing is registered until the Bid Coordinator
    confirms."""
    capture = django_capture_on_commit_callbacks
    bid = _bid(team, "SAMPLE-B81A-1")
    base = _upload(bid, "SAMPLE-Specs.pdf", SPECS, team, capture)
    assert _check(base) is None  # a plain new file: nothing to show
    _register(bid, "SPEC-01", base, team)

    # An identical file: shown as a duplicate, never registered a second time.
    copy = _upload(bid, "SAMPLE-Specs-copy.pdf", SPECS, team, capture)
    dup = _check(copy)
    assert dup is not None and (dup.kind, dup.status, dup.doc_id) == ("Duplicate", "Duplicate",
                                                                       "SPEC-01")  # fmt: skip
    assert "identical to Doc ID SPEC-01" in dup.found
    with pytest.raises(ValueError, match="already registered as Doc ID SPEC-01"):
        _register(bid, "SPEC-02", copy, team)
    assert not AiOffer.objects.filter(source=f"upload_check:{dup.pk}").exists()

    # Addendum by file name, amendment / SF 30 by first page; a new revision by file name
    # and by a registered Doc ID named on the first page.
    named = _upload(bid, "SAMPLE_Addendum_01.pdf", _pdf(["SAMPLE ADDENDUM NO. 1"]), team, capture)
    paged = _upload(
        bid,
        "SAMPLE-notice.pdf",
        _pdf(["STANDARD FORM 30\nSAMPLE AMENDMENT OF SOLICITATION"]),
        team,
        capture,
    )
    newer = _upload(
        bid, "SAMPLE-Specs.pdf", _pdf(["SAMPLE PROJECT MANUAL\nSAMPLE REV 1"]), team, capture
    )
    cites = _upload(bid, "SAMPLE-pages.pdf", _pdf(["SAMPLE pages replacing SPEC-01 page 3"]),
                    team, capture)  # fmt: skip
    plain = _upload(bid, "SAMPLE-photo.pdf", _pdf(["SAMPLE site photo"]), team, capture)
    found = {f.name: _check(f) for f in (named, paged, newer, cites)}
    assert _check(plain) is None
    assert {n: (c.kind, c.status, c.doc_id) for n, c in found.items() if c} == {
        "SAMPLE_Addendum_01.pdf": ("Addendum", "Proposed", ""),
        "SAMPLE-notice.pdf": ("Addendum", "Proposed", ""),
        "SAMPLE-Specs.pdf": ("Revision", "Proposed", "SPEC-01"),
        "SAMPLE-pages.pdf": ("Revision", "Proposed", "SPEC-01"),
    }
    assert "file name" in found["SAMPLE_Addendum_01.pdf"].found  # type: ignore[union-attr]
    assert "first page" in found["SAMPLE-notice.pdf"].found  # type: ignore[union-attr]
    for row in found.values():
        assert row is not None
        offer = AiOffer.objects.get(source=f"upload_check:{row.pk}")
        assert (offer.task_id, offer.bid_id, offer.accepted_by) == ("EST-13", bid.bid_id, None)
    # Nothing is registered until the Bid Coordinator confirms.
    assert list(Document.objects.filter(bid=bid).values_list("doc_id", flat=True)) == ["SPEC-01"]
    assert [c.file.name for c in uploadchecks.proposals(bid)] == [
        "SAMPLE-pages.pdf",
        "SAMPLE-Specs.pdf",
        "SAMPLE-notice.pdf",
        "SAMPLE_Addendum_01.pdf",
    ]

    add = found["SAMPLE_Addendum_01.pdf"]
    assert add is not None
    doc = uploadchecks.confirm(add, team.coordinator, doc_id="ADD-01", marking="None")
    assert (doc.document_type, doc.attachment_id, doc.sha256) == ("Addendum", named.file_id,
                                                                   named.sha256)  # fmt: skip
    rev = found["SAMPLE-Specs.pdf"]
    assert rev is not None
    uploadchecks.confirm(rev, team.coordinator, doc_id="SPEC-01-R1", marking="None")
    old = Document.objects.get(bid=bid, doc_id="SPEC-01")
    assert old.superseded_by == "SPEC-01-R1"
    assert Document.objects.get(bid=bid, doc_id="SPEC-01-R1").document_type == "Specifications"
    add.refresh_from_db()
    assert (add.status, add.registered_doc_id, add.decided_by) == ("Confirmed", "ADD-01",
                                                                   team.coordinator)  # fmt: skip


@pytest.mark.django_db
def test_b81a_decisions_need_the_bid_coordinator(
    team: Team,  # noqa: F811
    django_capture_on_commit_callbacks: Capture,
) -> None:
    """Only the Bid Coordinator decides; a duplicate is never confirmed; a dismissal needs a
    reason; a decision is made once; a generated output is not an upload."""
    capture = django_capture_on_commit_callbacks
    bid = _bid(team, "SAMPLE-B81A-2")
    base = _upload(bid, "SAMPLE-Specs.pdf", SPECS, team, capture)
    _register(bid, "SPEC-01", base, team)
    dup = _check(_upload(bid, "SAMPLE-again.pdf", SPECS, team, capture))
    add = _check(_upload(bid, "SAMPLE Amendment 2.pdf", _pdf(["SAMPLE"]), team, capture))
    assert dup is not None and add is not None
    with pytest.raises(uploadchecks.CheckRefused, match="Bid Coordinator"):
        uploadchecks.confirm(add, team.estimator, doc_id="ADD-02", marking="None")
    with pytest.raises(uploadchecks.CheckRefused, match="duplicate"):
        uploadchecks.confirm(dup, team.coordinator, doc_id="X-1", marking="None")
    with pytest.raises(uploadchecks.CheckRefused, match="marking"):
        uploadchecks.confirm(add, team.coordinator, doc_id="ADD-02", marking="")
    with pytest.raises(uploadchecks.CheckRefused, match="already used"):
        uploadchecks.confirm(add, team.coordinator, doc_id="SPEC-01", marking="None")
    with pytest.raises(uploadchecks.CheckRefused, match="reason"):
        uploadchecks.dismiss(add, team.coordinator, " ")
    uploadchecks.dismiss(add, team.coordinator, "SAMPLE: a vendor brochure, not an addendum")
    with pytest.raises(uploadchecks.CheckRefused, match="dismissed"):
        uploadchecks.confirm(add, team.coordinator, doc_id="ADD-02", marking="None")
    assert Document.objects.filter(bid=bid).count() == 1

    # A filled SF 30 stored by the program (referred to by its record when it commits).
    from app.estimating.models import QuoteLevel

    with capture(execute=True):
        made = BidFile.objects.create(
            bid_ref=str(bid.bid_id), name="SF 30 SAMPLE filled.pdf", revision=1,
            sha256="ab" * 32, size=1, uploaded_by=str(team.estimator.pk), path="x/y",
        )  # fmt: skip
        level = QuoteLevel(bid=bid, level_id="LV-GEN", as_of=date(2026, 11, 20),
                           original_attachment=made, created_by=team.estimator)  # fmt: skip
        for name in ("original_amount", "freight", "tax", "bond", "leveled_amount"):
            setattr(level, name, Tracked.unknown("SAMPLE"))
        level.save()
    assert _check(made) is None


def _due(bid: Bid, day: date) -> None:
    zone = ZoneInfo(bid.due_tz)
    Bid.objects.filter(pk=bid.pk).update(due_utc=datetime.combine(day, time(14, 0), zone))
    bid.refresh_from_db()


@pytest.mark.django_db
def test_at_e40_quote_validity(team: Team) -> None:  # noqa: F811
    """AT-E40: a quote that expires before the bid's due date or before the end of the
    validity period is flagged and notifies the estimator at the 11.6 intervals; a quote
    with no Expiration shows Unknown."""
    bid = _bid(team, "SAMPLE-B81A-3")
    today = timezone.localtime(timezone.now(), ZoneInfo(bid.due_tz)).date()  # the bid's zone
    due = today + timedelta(days=10)
    _due(bid, due)
    file_id = _file(bid, "SAMPLE-quotes.pdf", team.estimator).file_id
    days = {"Q-OK": 45, "Q-SHORT": 5, "Q-EARLY": -7, "Q-GONE": -11}  # from the due date
    for level_id, offset in days.items():
        _quote(bid, team, level_id, file_id, expires=(due + timedelta(days=offset)).isoformat())
    _quote(bid, team, "Q-NONE", file_id)

    # The validity period is Unknown until its days are recorded: only the due date counts.
    words = {v.level_id: v.words for v in quotevalidity.validities(bid)}
    assert words["Q-NONE"] == "Unknown: no Expiration"
    assert words["Q-SHORT"].startswith("Valid through")
    assert "validity period is Unknown" in words["Q-SHORT"]
    releaseterms.record_terms(bid, by=team.estimator, bid_validity_days=Tracked(
        Decimal(30), Marker.NONE, source_ref="SAMPLE solicitation L.7"))  # fmt: skip
    found = {v.level_id: v for v in quotevalidity.validities(bid)}
    assert {k for k, v in found.items() if v.flagged} == {"Q-SHORT", "Q-EARLY", "Q-GONE"}
    end = (due + timedelta(days=30)).isoformat()
    assert found["Q-SHORT"].reasons == (
        f"expires {(due + timedelta(days=5)).isoformat()}, before the end of the bid validity "
        f"period {end}",
    )
    assert len(found["Q-EARLY"].reasons) == 2  # before the due date and the validity end
    assert found["Q-GONE"].reasons[0].startswith("expired on")
    assert found["Q-OK"].words.startswith("Valid through") and found["Q-NONE"].expires is None

    # On the Quotes page (T7 grid) and among the estimate's open items; no release check.
    column = next(c for c in grids.GRIDS["quotes"].columns if c.name == "validity")
    cells = {r.level_id: grids.cell(r, column) for r in bid.quote_levels.all()}
    assert cells["Q-NONE"] == "Unknown: no Expiration" and cells["Q-SHORT"].startswith("Flagged")
    assert not column.export
    items = {
        e.field_key: e for e in missing.missing_inputs(bid) if e.field_key.startswith("quote:")
    }
    assert set(items) == {"quote:Q-SHORT", "quote:Q-EARLY", "quote:Q-GONE"}
    assert items["quote:Q-SHORT"].owner == "Estimator" and not items["quote:Q-SHORT"].blocks

    # Notified at 24 hours and 1 hour before it expires; never twice; none once expired.
    early = bid.quote_levels.get(level_id="Q-EARLY")
    expiry = quotevalidity.expiry_time(early)
    assert expiry is not None
    first = quotevalidity.run(expiry - timedelta(hours=23))
    assert {(n.event_id, n.point) for n in first} == {("quote:Q-EARLY", "24 hours")}
    assert team.estimator in {n.recipient for n in first}
    assert "quote Q-EARLY" in first[0].text and "before the bid's due date" in first[0].text
    assert quotevalidity.run(expiry - timedelta(hours=22)) == []
    last = quotevalidity.run(expiry - timedelta(minutes=30))
    assert {n.point for n in last} == {"1 hour"}
    assert quotevalidity.run(expiry + timedelta(minutes=1)) == []
    ok = bid.quote_levels.get(level_id="Q-OK")
    ok_expiry = quotevalidity.expiry_time(ok)
    assert ok_expiry is not None and quotevalidity.run(ok_expiry - timedelta(minutes=30)) == []
    assert DeadlineNotice.objects.filter(bid=bid, event_id="quote:Q-OK").count() == 0
