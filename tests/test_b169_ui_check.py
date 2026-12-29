"""B169 (BS-101): faults found by the full interface check of 2026-12-29. SAMPLE data only."""

from pathlib import Path

import pytest
from test_b18a_steps import Team, _bid
from test_b21a_markups import team as team

from app.estimating.grids import GRIDS, _parse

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
