"""T15 (design 8.9.4 Exports; AT-T44): the takeoff as XML and as a summary PDF.
SAMPLE bids only."""

import hashlib
from decimal import Decimal
from typing import Any
from xml.etree import ElementTree as ET

import pypdfium2 as pdfium  # type: ignore[import-untyped]
import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b38a_workbook import _bid

from app.core.models import DownloadLog, Outcome
from app.estimating.models import Bid, BidCategory
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import qa, takeoffexports
from app.takeoff.detail import current_lines, save_line
from app.takeoff.lineedit import mark_superseded

pytestmark = pytest.mark.django_db
D = Decimal


def _n(text: str, marker: Marker = Marker.NONE) -> Tracked:
    return Tracked(D(text), marker, reason="SAMPLE" if marker is Marker.KNOWN_ZERO else None)


def _more(bid: Bid, people: Team, description: str, raw: Tracked, **values: Any) -> Any:
    given = {"package": "MECH", "method": "Counted", "unit": "EA", "confidence": "High", **values}
    return save_line(bid, description=description, raw_quantity=raw, by=people.manager, **given)


def _xml(bid: Bid) -> ET.Element:
    return ET.fromstring(takeoffexports.to_xml(bid))  # noqa: S314  # our own output


def test_at_t44_the_exports_equal_the_grid(team: Team) -> None:
    bid, run, hidden = _bid(team)
    _more(bid, team, "SAMPLE valve", _n("4"), waste=_n("0.10"), texts={"location": "Roof"})
    _more(bid, team, "SAMPLE <tee> & \x07cap", _n("3"))  # no waste % entered
    gone = _more(bid, team, "SAMPLE superseded", _n("99"))
    mark_superseded(gone, reason="SAMPLE", by=team.manager)

    root = _xml(bid)
    lines = {str(n.findtext("item_id")): n for n in root.findall("line")}
    assert set(lines) == {ln.item_id for ln in current_lines(bid)}
    assert gone.item_id not in lines
    names = [name for name, _ in takeoffexports.FIELDS]
    assert all([c.tag for c in n] == names for n in lines.values())
    # Unknown is the word, never 0
    unknown = lines[hidden.item_id].find("quantity")
    assert unknown is not None and (unknown.text, unknown.get("marker")) == ("Unknown", "Unknown")
    assert lines[run.item_id].findtext("quantity") == "15"
    assert lines[run.item_id].findtext("layer") == "MECH"
    assert "SAMPLE <tee> & cap" in {n.findtext("description") for n in lines.values()}

    # the XML's lines and the PDF's totals foot to the takeoff's own package totals
    context = takeoffexports.summary_context(bid)
    shown = {(t.group, t.unit): t for t in context["packages"]}  # type: ignore[attr-defined]
    for (package, unit), want in qa.package_totals(bid).items():
        held = [n for n in lines.values()
                if (n.findtext("package"), n.findtext("unit")) == (package, unit)]  # fmt: skip
        texts = [str(n.findtext("quantity_with_waste")) for n in held]
        known = [D(t) for t in texts if t != "Unknown"]
        footed = D(0)
        for value in known:
            footed += value
        assert (footed, len(texts) - len(known)) == (want.known_subtotal, want.unknown_count)
        assert shown[package, unit].with_waste == takeoffexports.total_text(want)
        assert shown[package, unit].lines == len(held)
    assert shown["MECH", "LF"].quantity == "15 known + 1 Unknown"
    assert shown["MECH", "LF"].with_waste == "15.75 known + 1 Unknown"
    assert shown["MECH", "EA"].quantity == "7"
    assert shown["MECH", "EA"].with_waste == "4.4 known + 1 Unknown"
    places = {(t.group, t.unit): t.quantity for t in context["locations"]}  # type: ignore[attr-defined]
    assert places["Roof", "EA"] == "4"
    assert places[takeoffexports.NO_LOCATION, "EA"] == "3"

    pdf = pdfium.PdfDocument(takeoffexports.to_pdf(bid))
    text = " ".join(" ".join(pg.get_textpage().get_text_bounded().split()) for pg in pdf)
    assert "1 line with an Unknown quantity: not in the totals" in text
    assert "Lines with an Unknown quantity" in text and "15.75 known + 1 Unknown" in text
    assert all(text.count(item) >= 1 for item in lines) and text.count(hidden.item_id) >= 2
    assert gone.item_id not in text


def test_t15_downloads_are_logged_and_for_the_team_only(team: Team) -> None:
    bid, _run, _hidden = _bid(team)
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(reverse("takeoff_page", args=[bid.bid_id])).content.decode()
    outsider = _client(team.admin, team.admin_secret)
    for name, start, ending, kind in (
        ("takeoff_export_xml", b"<?xml", ".xml", "application/xml"),
        ("takeoff_export_summary", b"%PDF", ".pdf", "application/pdf"),
    ):
        url = reverse(name, args=[bid.bid_id])
        assert f'href="{url}"' in page
        answer = client.get(url)
        assert answer.status_code == 200 and answer.content.startswith(start)
        assert answer["Content-Type"] == kind and ending in answer["Content-Disposition"]
        log = DownloadLog.objects.filter(bid_id=str(bid.bid_id)).latest("download_id")
        assert log.outcome == Outcome.ALLOWED
        assert log.detail["sha256"] == hashlib.sha256(answer.content).hexdigest()
        assert outsider.get(url).status_code == 403
        refused = DownloadLog.objects.filter(bid_id=str(bid.bid_id)).latest("download_id")
        assert refused.outcome == Outcome.REFUSED
        assert client.post(url).status_code == 405


def test_t15_carries_the_marking(team: Team) -> None:
    bid, _run, _hidden = _bid(team)
    assert _xml(bid).get("marking") is None
    BidCategory.objects.create(
        bid=bid, category=InformationCategory.CUI.value, created_by=team.manager
    )
    root = _xml(bid)
    assert root.get("marking") == "CUI" and root.find("designation") is not None
    pdf = pdfium.PdfDocument(takeoffexports.to_pdf(bid))
    for sheet in pdf:
        assert sheet.get_textpage().get_text_bounded().count("CUI") >= 2  # top and bottom


def test_t15_total_in_words() -> None:
    from app.rules.tracked import total

    na = Tracked.not_applicable("SAMPLE")
    text = takeoffexports.total_text
    assert text(total([Tracked.unknown("SAMPLE")])) == "Unknown (1)"
    assert text(total([na])) == "Not applicable"
    assert text(total([_n("2"), _n("3", Marker.NOT_VERIFIED)])) == "5 (1 Not verified)"
    assert text(total([_n("0", Marker.KNOWN_ZERO)])) == "0"
