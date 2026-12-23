"""B121: superseding a takeoff line supersedes its item (design 6.2, 7.4f G-12, 8.7; bsbugs
BS-027). SAMPLE data only."""

from importlib import import_module

import pytest
from django.apps import apps
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b109b_line_page import _measured

from app.core.models import Item, ItemStatus
from app.estimating import scope
from app.estimating.models import EstimateLine
from app.takeoff.lineedit import mark_superseded
from app.takeoff.models import DetailLine, SupersededLine

pytestmark = pytest.mark.django_db


def _status(line: DetailLine) -> str:
    return Item.objects.get(bid=line.bid, item_id=line.item_id).status


def _asked(line: DetailLine) -> bool:
    return any(line.item_id in reason for reason in scope.problems(line.bid))


def test_b121_a_superseded_line_leaves_scope_coverage(team: Team) -> None:  # noqa: F811
    line = _measured(team)
    assert _asked(line)  # G-12 condition 1: no performer yet
    mark_superseded(line, reason="SAMPLE duplicate run", by=team.estimator)
    assert _status(line) == ItemStatus.SUPERSEDED and not _asked(line)
    assert DetailLine.objects.filter(pk=line.pk).exists()  # nothing is deleted (8.7)


def test_b121_a_priced_item_stays_active(
    team: Team,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With an estimate line the item stays, so the price can still be corrected."""
    line = _measured(team)
    real = EstimateLine.objects.filter

    class _Priced:
        @staticmethod
        def exists() -> bool:
            return True

    monkeypatch.setattr(EstimateLine.objects, "filter", lambda **k: _Priced())
    mark_superseded(line, reason="SAMPLE", by=team.estimator)
    monkeypatch.setattr(EstimateLine.objects, "filter", real)
    assert _status(line) == ItemStatus.ACTIVE and _asked(line)


def test_b121_the_migration_closes_items_replaced_before(team: Team) -> None:  # noqa: F811
    line = _measured(team)
    SupersededLine.objects.create(line=line, reason="SAMPLE before B121", created_by=team.estimator)
    assert _status(line) == ItemStatus.ACTIVE
    import_module("app.takeoff.migrations.0018_supersede_items").supersede(apps, None)
    assert _status(line) == ItemStatus.SUPERSEDED
