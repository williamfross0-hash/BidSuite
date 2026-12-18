"""B54c: entry grids for the 7.4f / 7.4 / 7.4e scope records on the B19a grid engine.

SAMPLE data only. Every grid saves through the B54a / B54b services (scope.py,
scopeterms.py); their refusals are shown per column.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b19a_grids import _csv, _file
from test_b20a_estimate import _item
from test_b21a_markups import team as team  # noqa: PLC0414
from test_b22_quotes import _quote
from test_b54a_scope import _sample
from test_b54b_scope_terms import _t1

from app.core.contracts import Role
from app.core.models import DownloadLog
from app.estimating import grids, scope, scopegrids, scopeterms, steps
from app.estimating.grids import KEY_SEP, GridInputError
from app.estimating.models import (
    Allowance,
    Bid,
    Exclusion,
    Qualification,
    QuoteDistribution,
    QuoteFlowdownException,
    QuoteScopeItem,
    ScopeAssignment,
    TradePackage,
    UnresolvedScope,
)
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]

KEYS = (
    "trade-packages",
    "scope-assignments",
    "exclusions",
    "allowances",
    "unresolved-scope",
    "quote-coverage",
    "qualifications",
    "flowdown-exceptions",
    "quote-distribution",
)
RESP = {"furnish": "Unknown", "install": "Unknown", "test": "Unknown", "warrant": "Unknown"}
REC = "SAMPLE Insulation Co"

# (grid key, the new row's form, the row ID, the changes posted on its edit page)
CASES: list[tuple[str, dict[str, str], str, dict[str, str]]] = [
    (
        "trade-packages",
        {"package_id": "PK-INS", "title": "SAMPLE insulation", "performer": "Subcontract"},
        "PK-INS",
        {"title": "SAMPLE insulation and jacketing"},
    ),
    (
        "scope-assignments",
        {"item_id": "MP-0001", "performer": "Subcontract", "package_id": "PK-SUB", **RESP},
        "MP-0001",
        {"basis": "SAMPLE sub carries it"},
    ),
    (
        "exclusions",
        {
            "exclusion_id": "EX-001",
            "item_id": "MP-0001",
            "description": "SAMPLE",
            "reason": "SAMPLE by others",
            "owner": "SAMPLE estimator",
            "disclosed_in_package": "Y",
        },
        "EX-001",
        {"disclosed_in_package": "N"},
    ),
    (
        "allowances",
        {
            "allowance_id": "AL-001",
            "description": "SAMPLE allowance",
            "basis": "SAMPLE owner direction",
            "amount": "1500",
            "owner": "SAMPLE",
        },
        "AL-001",
        {"amount": "Known zero: SAMPLE owner withdrew it"},
    ),
    (
        "unresolved-scope",
        {
            "scope_id": "US-001",
            "description": "SAMPLE unclear scope",
            "treatment": "Allowance",
            "allowance_id": "AL-001",
        },
        "US-001",
        {"owner": "SAMPLE estimator"},
    ),
    (
        "quote-coverage",
        {"level_id": "LV-001", "item_id": "MP-0001", "coverage": "Excluded"},
        f"LV-001{KEY_SEP}MP-0001",
        {"coverage": "Included", "note": "SAMPLE revised quote"},
    ),
    (
        "qualifications",
        {
            "qual_id": "Q-001",
            "kind": "Clarification",
            "text": "SAMPLE",
            "permitted_req_id": "R-001",
            "disclosed": "Y",
        },
        "Q-001",
        {"kind": "Assumption"},
    ),
    (
        "flowdown-exceptions",
        {"level_id": "LV-001", "req_id": "R-001", "exception": "SAMPLE takes exception"},
        f"LV-001{KEY_SEP}R-001",
        {"exception": "SAMPLE exception withdrawn in part"},
    ),
    (
        "quote-distribution",
        {
            "package": "PK-SUB",
            "recipient": REC,
            "quote_level_id": "LV-001",
            "covers_revision": "Unknown",
        },
        f"PK-SUB{KEY_SEP}P1{KEY_SEP}{REC}",
        {"covers_revision": "Yes", "sent_date": "2026-11-20"},
    ),
]


def _scope_bid(team: Team, bid_no: str, monkeypatch: pytest.MonkeyPatch) -> Bid:
    """B54a's sample + item MP-0001, quote LV-001 (PK-SUB), T1 row R-001 and revision P1."""
    bid = _sample(team, bid_no)
    by = team.estimator
    _item(bid, team, "MP-0001")
    _quote(bid, team, "LV-001", _file(bid, "SAMPLE quote LV-001.pdf", by).pk, work_package="PK-SUB")
    _t1(bid, by, "R-001", "SAMPLE exclusions permitted")
    monkeypatch.setitem(steps.OUTPUT_PROBES, "preliminary_scope_map", lambda b: True)
    monkeypatch.setitem(
        steps.OUTPUT_PROBES, "scope_map", lambda b: False
    )  # B95: only the preliminary one
    scopeterms.issue_revision(bid, "PK-SUB", by=by)
    return bid


def _saved(bid: Bid) -> dict[str, Any]:
    return {
        "trade-packages": TradePackage.objects.get(bid=bid, package_id="PK-INS").title,
        "scope-assignments": ScopeAssignment.objects.get(bid=bid, item_id="MP-0001").basis,
        "exclusions": Exclusion.objects.get(bid=bid, exclusion_id="EX-001").disclosed_in_package,
        "allowances": getattr(Allowance.objects.get(bid=bid, allowance_id="AL-001"), "amount"),  # noqa: B009
        "unresolved-scope": UnresolvedScope.objects.get(bid=bid, scope_id="US-001").owner,
        "quote-coverage": QuoteScopeItem.objects.get(bid=bid, level_id="LV-001").coverage,
        "qualifications": Qualification.objects.get(bid=bid, qual_id="Q-001").kind,
        "flowdown-exceptions": QuoteFlowdownException.objects.get(bid=bid).exception,
        "quote-distribution": QuoteDistribution.objects.get(bid=bid).covers_revision,
    }


def test_b54c_scope_grids_edit_and_export(
    team: Team, monkeypatch: pytest.MonkeyPatch, django_capture_on_commit_callbacks: Commit
) -> None:
    """B54c Done when: each of the nine grids lists, adds, edits and exports its rows for
    the bid team (a download-log row per export)."""
    bid = _scope_bid(team, "SAMPLE-B54C-1", monkeypatch)
    client = _client(team.estimator, team.estimator_secret)
    bid_page = client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    for key in KEYS:
        assert reverse("bid_grid", args=[bid.bid_id, key]) in bid_page

    for key, data, row_id, changes in CASES:
        new = reverse("bid_grid_new", args=[bid.bid_id, key])
        assert client.get(new).status_code == 200
        r = client.post(new, data)
        assert r.status_code == 302, (key, r.content.decode())
        page = client.get(reverse("bid_grid", args=[bid.bid_id, key])).content.decode()
        edit = reverse("bid_grid_row", args=[bid.bid_id, key, row_id])
        assert f'href="{edit}"' in page, key
        assert client.get(edit).status_code == 200
        r = client.post(edit, {**data, **changes})
        assert r.status_code == 302, (key, r.content.decode())

    saved = _saved(bid)
    assert saved["trade-packages"] == "SAMPLE insulation and jacketing"
    assert saved["scope-assignments"] == "SAMPLE sub carries it"
    assert saved["exclusions"] is False
    assert saved["allowances"].marker is Marker.KNOWN_ZERO
    assert saved["unresolved-scope"] == "SAMPLE estimator"
    assert saved["quote-coverage"] == "Included"
    assert saved["qualifications"] == "Assumption"
    assert saved["flowdown-exceptions"] == "SAMPLE exception withdrawn in part"
    assert saved["quote-distribution"] == "Yes"

    # The current package revision is shown read-only on the trade packages grid.
    page = client.get(reverse("bid_grid", args=[bid.bid_id, "trade-packages"])).content.decode()
    assert "<td>P1</td>" in page and "<td>None released</td>" in page

    for key in KEYS:
        grid = grids.GRIDS[key]
        with django_capture_on_commit_callbacks(execute=True):
            r = client.get(reverse("bid_grid_export", args=[bid.bid_id, key]))
        lines = _csv(r)
        assert lines[0] == [c.header for c in grid.columns if c.export], key
        assert len(lines) >= 2, key
    refs = {f"grid:{g}:{bid.bid_id}" for g in ("7.4f", "7.4", "7.4e")}
    logs = DownloadLog.objects.filter(file_ref__in=refs, outcome="Allowed")
    assert logs.count() == len(KEYS)
    lines = _csv(client.get(reverse("bid_grid_export", args=[bid.bid_id, "allowances"])))
    assert lines[1][4] == "0 (Known zero)"  # never shown as a bare 0 (5.1)


def test_b54c_service_refusals_per_column(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    """The services' refusals (bid team, F-10, released revision, references) come back on
    the column they concern, on the grid page as well."""
    bid = _scope_bid(team, "SAMPLE-B54C-2", monkeypatch)
    by = team.estimator

    def refused(key: str, data: dict[str, str], row: Any = None, user: Any = by) -> dict[str, str]:
        with pytest.raises(GridInputError) as exc:
            grids.save_row(grids.GRIDS[key], bid, user, data, row)
        return dict(exc.value.errors)

    # F-10: MP-EST-0001's T5 line carries labor cost, so it cannot be a Service quote item.
    errors = refused(
        "scope-assignments",
        {"item_id": "MP-EST-0001", **RESP, "performer": "Service quote"},
        row=ScopeAssignment.objects.get(bid=bid, item_id="MP-EST-0001"),
    )
    assert "F-10" in errors["performer"]
    assert (
        "MP-9999"
        in refused("scope-assignments", {"item_id": "MP-9999", "performer": "Subcontract", **RESP})[
            "item_id"
        ]
    )
    assert refused("scope-assignments", {"item_id": "MP-0001", **RESP, "performer": "Maybe"}) == {
        "performer": "not one of the listed values"
    }
    # 7.3b: a package with no released revision cannot be distributed.
    errors = refused(
        "quote-distribution", {"package": "PK-MECH", "recipient": REC, "covers_revision": "Unknown"}
    )
    assert errors == {"package": "the package has no released revision yet"}
    assert refused(
        "quote-distribution", {"package": "PK-NONE", "recipient": REC, "covers_revision": "Unknown"}
    ) == {"package": "not a trade package of the latest bid version"}
    # Several-ID keys: an unknown quote, a duplicate key.
    assert refused(
        "quote-coverage", {"level_id": "LV-404", "item_id": "MP-0001", "coverage": "Excluded"}
    ) == {"level_id": "no LV-404 on this bid"}
    scope.mark_quote_scope(bid, "LV-001", "MP-0001", "Excluded", by=by)
    errors = refused(
        "quote-coverage", {"level_id": "LV-001", "item_id": "MP-0001", "coverage": "Qualified"}
    )
    assert errors == {"level_id": f"LV-001{KEY_SEP}MP-0001 is already used on this bid"}
    # A database refusal (Excluded with no exclusion is caught by the service's CHECK).
    assert (
        "refused by the database"
        in refused("scope-assignments", {"item_id": "MP-0001", "performer": "Excluded", **RESP})[""]
    )
    # Only the bid team records scope rows (the service's rule).
    outsider, _ = _account("b54c-outsider", role=Role.USER)
    data = {
        "exclusion_id": "EX-9",
        "description": "SAMPLE",
        "reason": "SAMPLE",
        "owner": "SAMPLE",
        "disclosed_in_package": "Y",
    }
    assert refused("exclusions", data, user=outsider) == {
        "": "only the bid team may record scope coverage"
    }

    # A distribution row for an earlier revision is kept as sent.
    scopeterms.record_distribution(bid, "PK-SUB", REC, by=by, covers_revision="Yes")
    monkeypatch.setitem(steps.OUTPUT_PROBES, "scope_map", lambda b: True)
    assert scopeterms.issue_revision(bid, "PK-SUB", by=by) == "R2"
    old = QuoteDistribution.objects.get(bid=bid, package_revision="P1")
    errors = refused("quote-distribution", {"covers_revision": "Yes"}, row=old)
    assert errors == {"package_revision": "an earlier revision's row is kept as sent"}
    grids.save_row(
        grids.GRIDS["quote-distribution"],
        bid,
        by,
        {"package": "PK-SUB", "recipient": REC, "covers_revision": "Yes"},
    )
    assert refused(
        "quote-distribution", {"package": "PK-SUB", "recipient": REC, "covers_revision": "No"}
    ) == {"recipient": "already recorded for R2"}

    # On the page: the refusal is shown next to its column, status 400.
    client = _client(team.estimator, team.estimator_secret)
    row_id = "MP-EST-0001"
    r = client.post(
        reverse("bid_grid_row", args=[bid.bid_id, "scope-assignments", row_id]),
        {**RESP, "performer": "Service quote", "package_id": "PK-MECH"},
    )
    assert r.status_code == 400 and "7.4f F-10" in r.content.decode()
    missing = reverse("bid_grid_row", args=[bid.bid_id, "quote-coverage", "LV-001"])
    assert client.get(missing).status_code == 404  # a several-ID key needs every part


@pytest.mark.parametrize("who", ["outsider", "admin", "signed_out"])
def test_b54c_only_the_bid_team_opens_the_scope_grids(
    team: Team, who: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    bid = _scope_bid(team, f"SAMPLE-B54C-{who}", monkeypatch)
    if who == "signed_out":
        client = Client()
    else:
        role = Role.ADMINISTRATOR if who == "admin" else Role.USER
        user, secret = _account(f"b54c-{who}", role=role)
        client = _client(user, secret)
    for key in KEYS:
        for name in ("bid_grid", "bid_grid_new", "bid_grid_export"):
            r = client.get(reverse(name, args=[bid.bid_id, key]))
            assert r.status_code == (302 if who == "signed_out" else 403), (key, name)
        r = client.post(reverse("bid_grid_new", args=[bid.bid_id, key]), {})
        assert r.status_code == (302 if who == "signed_out" else 403)
    refused = DownloadLog.objects.filter(file_ref__startswith="grid:7.4", outcome="Refused")
    assert refused.filter(bid_id=str(bid.bid_id)).count() == len(KEYS)
    assert not TradePackage.objects.filter(bid=bid, package_id="").exists()


def _render(key: str, bid: Bid, params: dict[str, str]) -> int:
    grid = grids.GRIDS[key]
    cols = [c for c in grid.columns if c.listed]
    with CaptureQueriesContext(connection) as ctx:
        [[grids.cell(r, c) for c in cols] for r in grids.page(grid, bid, params)]
    return len(ctx.captured_queries)


def test_b54c_grids_page_in_a_fixed_number_of_queries(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    """11.6: paged, sorted and filtered in the database; the current revision (a subquery)
    and the bid prime (prefetched) add no query per row."""
    bid = _scope_bid(team, "SAMPLE-B54C-Q", monkeypatch)
    by = team.estimator
    sorts = {
        "trade-packages": {"sort": "-performer", "f_title": "SAMPLE"},
        "qualifications": {"sort": "kind", "f_kind": "Clarification"},
        "quote-coverage": {"sort": "-coverage", "f_coverage": "Excluded"},
        "quote-distribution": {"sort": "recipient", "f_recipient": "SAMPLE"},
    }

    def add(n: int) -> None:
        scope.add_package(bid, f"PK-X{n}", "SAMPLE", by=by, performer="Supplier")
        scopeterms.issue_revision(bid, f"PK-X{n}", by=by)
        scopeterms.add_qualification(bid, f"Q-{n}", "Clarification", "SAMPLE", by=by)
        _item(bid, team, f"MP-X{n}")
        scope.mark_quote_scope(bid, "LV-001", f"MP-X{n}", "Excluded", by=by)
        scopeterms.record_distribution(bid, f"PK-X{n}", f"SAMPLE recipient {n}", by=by)

    add(1)
    before = {k: _render(k, bid, p) for k, p in sorts.items()}
    for n in range(2, 6):
        add(n)
    assert {k: _render(k, bid, p) for k, p in sorts.items()} == before
    rows = list(grids.page(scopegrids.PACKAGES, bid, {"f_package_id": "PK-X3"}))
    assert [r.package_id for r in rows] == ["PK-X3"] and rows[0].current_revision == "P1"
