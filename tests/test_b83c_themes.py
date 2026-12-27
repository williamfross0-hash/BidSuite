"""Block B83c: visual system, light and dark themes, page layout and print layouts (design
11.2a "Visual system", 11.6 Accessibility, 6.3 user_preference.theme; AT-UI10). SAMPLE data
only."""

import html as htmllib
import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pypdfium2  # type: ignore[import-untyped]
import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b17b_wizard import _client
from test_b17c2b_typed_snapshots import _card
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team
from test_b20b_estimate_grid import WAGE, _est_row, _item
from test_b63b1_outputs import _two_versions

from app.core import theme
from app.core.models import ItemOrigin, UserPreference
from app.core.templatetags.ui import marker
from app.estimating import outputs, reports
from app.estimating.outputs import Context
from app.estimating.rawdata import banner

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]

_BLOCK = re.compile(r"([^{}]+)\{([^{}]*)\}")
_VAR = re.compile(r"--([a-z-]+):(#[0-9a-f]{6})")
_CELL = re.compile(r"<t([dh])\b[^>]*>(.*?)</t\1>", re.DOTALL)
_TAG = re.compile(r"<[^>]+>")
_HIDE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|transparent")


def _palettes(css: str) -> dict[str, dict[str, str]]:
    """The colour variables of each theme as the served stylesheet sets them."""
    head, _, rest = css.partition("@media print{")
    found = {
        "Light": dict(_VAR.findall(head.split("\n")[0])),
        "Dark": dict(_VAR.findall(head.split("\n")[1])),
        "Print": dict(_VAR.findall(rest.split("}")[0])),
    }
    assert all(found.values())
    return found


def _theme_page(client: Client, url: str) -> str:
    return client.get(url).content.decode()


def _same_but_theme(light: str, dark: str) -> None:
    """The words a person reads are the same in both themes: only data-theme differs. Left
    out: the CSRF token, one-time messages, the tip's opening count and "what changed since
    you last opened" and the CSP nonce, which change with each opening."""

    def plain(page: str) -> str:
        page = re.sub(r'data-theme="(light|dark)"', "", page)
        page = re.sub(r'<aside id="first-time-tip".*?</aside>', "", page, flags=re.S)
        page = re.sub(r'<section id="what-changed".*?</section>', "", page, flags=re.S)
        page = re.sub(r'<ul id="messages".*?</ul>', "", page, flags=re.S)  # one-time messages
        page = re.sub(r"token='[^']*'", "", page)  # the grid script's CSRF token
        page = re.sub(r'nonce="[^"]*"', "", page)  # B98: the CSP nonce is new on each opening
        return re.sub(r'name="csrfmiddlewaretoken" value="[^"]*"', "", page)

    assert plain(light) == plain(dark)


def _pdf_text(pdf: bytes) -> str:
    """The PDF's text with all white space removed, after checking that no character is
    drawn beyond the right edge of its page (a column cut off by the page)."""
    texts = []
    for page in pypdfium2.PdfDocument(pdf):
        width = page.get_size()[0]
        found = page.get_textpage()
        right = [found.get_charbox(i)[2] for i in range(found.count_chars())]
        assert right and max(right) <= width, "a column runs off the page"
        texts.append(found.get_text_range())
    # The PDF reader marks a hyphen at a line end as U+FFFE; it is printed as "-".
    return re.sub(r"\s+", "", "".join(texts).replace("\ufffe", "-"))


def _cells(source: str) -> list[str]:
    """The text of every table cell of the HTML a PDF is drawn from."""
    body = source.split("<body>", 1)[1]
    cells = [htmllib.unescape(_TAG.sub("", c)) for _, c in _CELL.findall(body)]
    return [re.sub(r"\s+", "", c) for c in cells if c.strip()]


def test_at_ui10_themes_and_print(
    team: Team,
    settings: SettingsWrapper,
    tmp_path: Path,
    django_capture_on_commit_callbacks: Commit,
) -> None:
    """AT-UI10: the light and dark themes both meet WCAG 2.2 AA contrast; status is never
    shown by colour alone in either theme; print layouts of the release record and reports
    keep every column and marker."""
    # 1. Both themes (and print) meet WCAG 2.2 AA contrast, read from the served stylesheet.
    served = Client().get(reverse("stylesheet"))  # no sign-in: the sign-in page uses it too
    assert served.status_code == 200 and served["Content-Type"].startswith("text/css")
    css = served.content.decode()
    palettes = _palettes(css)
    assert palettes["Light"] == theme.PALETTES["Light"] == palettes["Print"]
    assert palettes["Dark"] == theme.PALETTES["Dark"] != palettes["Light"]
    for name, palette in palettes.items():
        for fg, bg, least in theme.PAIRS:
            ratio = theme.contrast(palette[fg], palette[bg])
            assert ratio >= least, f"{name}: {fg} on {bg} is {ratio:.2f}:1"
    assert theme.contrast("#000000", "#ffffff") == pytest.approx(21)
    rules = _BLOCK.findall(css.replace("\n", " "))
    # Colours come only from the palette variables (one accent, the rest neutral or status).
    shipped = theme.STYLESHEET.read_text(encoding="utf-8")
    shipped = re.sub(r"/\*.*?\*/", "", shipped, flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b|rgb\(", shipped)

    # 2. Each person chooses a theme, kept in user_preference (6.3); pages carry it.
    other = _client(team.lead, team.lead_secret)
    client = _client(team.estimator, team.estimator_secret)
    home = reverse("home")
    page = _theme_page(client, home)
    assert '<html data-theme="light"' in page and theme.stylesheet_url() in page
    assert 'id="preferences-link"' in page
    form = _theme_page(client, reverse("preferences"))
    assert 'name="theme" value="Light" checked' in form and 'value="Dark"' in form
    refused = client.post(reverse("preferences"), {"theme": "Purple"})
    assert refused.status_code == 400 and "Choose Light or Dark" in refused.content.decode()
    assert client.post(reverse("preferences"), {"theme": "Dark"}).status_code == 302
    assert UserPreference.objects.get(user=team.estimator).theme == "Dark"
    assert '<html data-theme="dark"' in _theme_page(client, home)
    assert '<html data-theme="light"' in _theme_page(other, home)  # kept per person
    assert Client().get(reverse("preferences")).status_code == 302  # sign in first

    # 3. Status is never shown by colour alone, in either theme: icon, word and official name
    # on My Bids and the bid page; Unknown and Not verified grid cells keep their words.
    with django_capture_on_commit_callbacks(execute=True):
        held = _bid(team, "SAMPLE-B83C-HOLD")
    pages = {}
    for chosen in ("Dark", "Light"):
        theme.set_theme(team.estimator, chosen)
        pages[chosen] = [
            _theme_page(client, url) for url in (home, reverse("bid_page", args=[held.bid_id]))
        ]
        my_bids, bid_page = pages[chosen]
        row = my_bids.split(f'id="bid-{held.bid_no}"', 1)[1].split("</tr>", 1)[0]
        for shown in (row, bid_page.split('id="status"', 1)[1]):
            assert '<span class="status status-stop">' in shown
            assert '<span class="status-icon" aria-hidden="true">⚠</span>' in shown
            assert "<strong>On hold" in shown and "<small>HOLD</small>" in shown
    for light, dark in zip(pages["Light"], pages["Dark"], strict=True):
        _same_but_theme(light, dark)
    for selector, body in rules:
        if re.search(r"\.(marker-|status)", selector):
            assert not _HIDE.search(body), f"{selector} hides its words"
    assert (marker("Unknown"), marker("40 (Not verified)"), marker("40")) == (
        "marker-unknown",
        "marker-nv",
        "",
    )

    _card(team.admin, timezone.localdate(), [(WAGE, "40", "10", "30")], "SAMPLE card")
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B83C-GRID")
    _item(bid, team, "MP-EST-0001")
    _item(bid, team, "MP-0002", ItemOrigin.TAKEOFF)
    new_url = reverse("bid_grid_new", args=[bid.bid_id, "estimate"])
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post(new_url, _est_row(team)).status_code == 302
        takeoff_row = {"item_id": "MP-0002", "quantity_source": "Takeoff", "prod_rate": "2",
                       "wage_class": WAGE}  # fmt: skip
        assert client.post(new_url, takeoff_row).status_code == 302
    grid = reverse("bid_grid", args=[bid.bid_id, "estimate"])
    grids = {}
    for chosen in ("Light", "Dark"):
        theme.set_theme(team.estimator, chosen)
        grids[chosen] = page = _theme_page(client, grid)
        assert '<td class="marker-unknown">Unknown</td>' in page
        assert '<td class="marker-nv num">40.00 (Not verified)</td>' in page
        assert '<td class="marker-unknown">' not in page.replace(
            '<td class="marker-unknown">Unknown', ""
        )  # the amber class is only on cells that read Unknown
    _same_but_theme(grids["Light"], grids["Dark"])

    # 4. Print: the release record and the reports keep every column and marker. Long text
    # wraps in its cell, so nothing is drawn past the page edge.
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    released = _two_versions(team, "SAMPLE-B83C-REL")
    ctx = Context(released, released.versions.get(seq=1), team.estimator,
                  datetime(2027, 3, 1, 15, 0, tzinfo=UTC), banner(released))  # fmt: skip
    source = outputs.release_record_html(ctx)
    text = _pdf_text(outputs.release_record(ctx))
    cells = _cells(source)
    for heading in ("ID", "Check", "Result", "Evidence", "Checkedby", "Date", "Designation"):
        assert heading in cells
    missing = [c for c in cells if c not in text]
    assert not missing, f"release record cells not printed: {missing[:5]}"
    assert "{% print_rules %}" not in source and '<table class="data" id="checks">' in source

    headers = tuple(f"SAMPLE column heading {n}" for n in range(1, 17))
    long_cell = "SAMPLE-" + "0123456789abcdef" * 4  # one unbroken word, wider than a column
    rows = tuple(
        tuple(
            long_cell if c == 3 else "Unknown" if c % 4 == 0 else f"{r}.{c} (Not verified)"
            for c in range(16)
        )
        for r in range(12)
    )
    table = reports.ReportTable(key="SAMPLE", title="SAMPLE wide report", filters_text="SAMPLE",
                                headers=headers, rows=rows,
                                totals=(("Total", "Unknown – 0 known + 12 Unknown"),))  # fmt: skip
    at = datetime(2027, 3, 1, 15, 0, tzinfo=UTC)
    source = reports.html(table, at)
    assert source.count('class="marker-unknown"') == 12 * 4
    assert source.count('class="marker-nv"') == 12 * 11
    text = _pdf_text(reports.to_pdf(table, at))
    for cell in _cells(source):
        assert cell in text, f"report cell not printed: {cell}"
    assert text.count("Unknown") >= 12 * 4 + 1 and text.count("Notverified") == 12 * 11

    # Screen pages printed from the browser: the print rules switch to the Light palette and
    # hide controls only, never a table cell, a marker or a status.
    printed = css.split("@media print{", 1)[1].split("\n", 1)[0]
    hidden = printed.split("}", 1)[1].split("{display:none", 1)[0].split(",")
    assert tuple(hidden) == theme.PRINT_HIDDEN
    assert not {"table", "tr", "td", "th", "thead", "tbody"} & set(hidden)
    assert not any(re.search(r"\.(marker-|status)", s) for s in hidden)
