"""B109h: viewer links to the previous and next sheet of the register and shows the latest
scale check (ported from the standalone takeoff app, 8.8; design 8.1 steps 3 and 4).

Done when: the first sheet links only forward, the second only back, and each shows its
latest scale check or that none is recorded (test_viewer_sheet_links_and_last_check).
SAMPLE drawings only; nothing is real bid data.
"""

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import _sheet
from test_b35b_viewer import _page, _url

from app.takeoff.models import Sheet


@pytest.mark.django_db
def test_viewer_sheet_links_and_last_check(team: Team) -> None:  # noqa: F811
    first = _sheet(team)
    second = Sheet.objects.get(pk=first.pk)
    second.pk, second.page, second.label = None, 2, "SAMPLE plan p2"
    second.save()
    client = _page(team, first)
    page = client.get(_url(first)).content.decode()
    assert 'id="previous-sheet"' not in page and f'href="{_url(second)}"' in page
    assert "Latest scale check: <strong>Pass</strong>" in page
    page = client.get(_url(second)).content.decode()
    assert 'id="next-sheet"' not in page and f'id="previous-sheet" href="{_url(first)}"' in page
    assert "No scale check recorded yet." in page
