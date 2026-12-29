"""B169 (BS-101): faults found by the full interface check of 2026-12-29. SAMPLE data only."""

from decimal import Decimal
from pathlib import Path

import pytest
from test_b18a_steps import Team, _bid
from test_b21a_markups import team as team

from app.core.templatetags.ui import tracked
from app.estimating.grids import GRIDS, _parse
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

ROOT = Path(__file__).resolve().parent.parent / "app"
pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("typed", ["SAMPLE ui check", "999999999", "-1", "1.5"])
def test_b169_a_wrong_file_is_refused_in_plain_words(team: Team, typed: str) -> None:
    grid = GRIDS["documents"]
    column = next(c for c in grid.columns if c.kind == "file")
    with pytest.raises(ValueError, match="^not a file of this bid$"):
        _parse(grid, _bid(team, "SAMPLE-B169-1"), column, typed, "")


def test_b169_wide_tables_scroll_in_their_own_box() -> None:
    pages = ROOT / "estimating/templates/estimating"
    for name in ("rom_new.html", "release_checks.html", "pricing_inputs.html"):
        assert 'class="wide-table"' in (pages / name).read_text(), name
    css = (ROOT / "core/static/core/bidsuite.css").read_text()
    assert ".wide-table { overflow-x: auto; }" in css


def test_b169_a_tracked_value_is_shown_in_words() -> None:
    cases = (
        (Tracked(Decimal("4.0000"), Marker.NONE, source_ref="SAMPLE"), "4"),
        (Tracked(Decimal("1007.7500"), Marker.NOT_VERIFIED, source_ref="SAMPLE"),
         "1,007.75 (Not verified)"),
        (Tracked.unknown("SAMPLE"), "Unknown"),
        (Tracked.not_applicable("SAMPLE"), "Not applicable"),
        (None, ""),
    )  # fmt: skip
    for value, words in cases:
        assert tracked(value) == words
