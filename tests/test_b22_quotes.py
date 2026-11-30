"""B22: T7 quote leveling with separate adjustments, and invitation records for the B3
quote coverage log (design 7.4 quote_level / level_adjustment, 7.4b T7, 7.6, 7.9b B3).
SAMPLE data only.

Done when: original quotes unchanged after leveling
(test_b22_original_quotes_unchanged_after_leveling); invitations recorded per package
(test_b22_invitations_recorded_per_package).
"""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from test_b11a_signin import _account
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b19a_grids import _csv, _file
from test_b19b_grids import _items
from test_b21a_markups import _row, _save

from app.core.contracts import Role
from app.core.models import DownloadLog
from app.estimating import grids, markups, quotes
from app.estimating.acceptance import Outcome
from app.estimating.models import (
    Bid,
    BidDeleteRefused,
    LevelAdjustment,
    OriginalQuoteEdit,
    QuoteLevel,
    SubInvitation,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
Commit = Callable[..., AbstractContextManager[Any]]

# Product 3 "T7 Quote Leveling" A–AC (header E without the placeholder company name).
T7_HEADERS = [
    "Level ID", "Item ID", "Work Package", "Bidder", "Internal (service) Quote (Y/N)",
    "Quote Ref", "Quote Date", "As-Of", "Expiration", "Addenda Acknowledged",
    "Original Quote Amount", "Scope Included", "Scope Excluded", "Freight", "Tax", "Bond",
    "Alternates", "Lead Time", "Flowdown Exceptions", "SAM.gov Exclusion Check Date",
    "Domestic-Content Evidence", "Adjustment Description", "Adjustment Amount",
    "Adjustment Basis", "Leveled Amount", "Selected (Y/N)", "Selection Reason",
    "Gap/Overlap Note", "Gap Owner",
]  # fmt: skip
B3_HEADERS = ["Invitation ID", "Package", "Vendor", "Date", "Method", "Contact",
              "Outreach Category", "Response", "Decline Reason", "Quote ID"]  # fmt: skip


@pytest.fixture
def team() -> Team:
    return Team()


@pytest.fixture
def quote_probe() -> Iterator[None]:
    """The app registers the T7 quote place at start-up; keep it registered after a test."""
    yield
    markups.register_priced_in("Quote", quotes.priced_in)


def _t(row: Any, name: str) -> Tracked:
    value: Tracked = getattr(row, name)
    return value


def _quote(bid: Bid, team: Team, level_id: str, file_id: int, **kw: str) -> QuoteLevel:
    data = {"level_id": level_id, "bidder": "SAMPLE Mech Supply", "as_of": "2026-11-20",
            "original_amount": "10000", "original_attachment": str(file_id),
            "freight": "Known zero: SAMPLE FOB jobsite", "tax": "500",
            "bond": "Not applicable: SAMPLE no bond required"} | kw  # fmt: skip
    row: QuoteLevel = grids.save_row(grids.GRIDS["quotes"], bid, team.estimator, data)
    return row


def _adjust(bid: Bid, team: Team, adj_id: str, level_id: str, amount: str, **kw: str) -> Any:
    data = {"adj_id": adj_id, "level_id": level_id, "amount": amount,
            "basis": "SAMPLE basis", "description": f"SAMPLE {adj_id}"} | kw  # fmt: skip
    return grids.save_row(grids.GRIDS["level-adjustments"], bid, team.estimator, data)


def test_b22_original_quotes_unchanged_after_leveling(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    """B22 Done when (CLAUDE.md 5, 7.4b T7): leveling adds separate adjustment rows with a
    basis; Leveled Amount = original + freight + tax + bond + adjustments; the original
    amount and file never change, on the grid or below it."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B22-1")
    _items(bid, team, "MP-0001")
    quote_file = _file(bid, "SAMPLE quote LV-001.pdf", team.estimator)
    other_file = _file(bid, "SAMPLE other.pdf", team.estimator)
    client = _client(team.estimator, team.estimator_secret)
    assert "Quote leveling" in client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()

    new = reverse("bid_grid_new", args=[bid.bid_id, "quotes"])
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(new, {"level_id": "LV-001", "item_id": "MP-0001",
                              "work_package": "SAMPLE 23 HVAC", "bidder": "SAMPLE Mech Supply",
                              "internal_pfc_quote": "N", "quote_ref": "SAMPLE-Q-1",
                              "as_of": "2026-11-20", "original_amount": "10000",
                              "original_attachment": quote_file.file_id, "tax": "500",
                              "freight": "Known zero: SAMPLE FOB jobsite",
                              "scope_out": "SAMPLE supports", "selected": "Y"})  # fmt: skip
        assert r.status_code == 302
    quote = QuoteLevel.objects.get(bid=bid, level_id="LV-001")
    assert _t(quote, "leveled_amount").marker is Marker.UNKNOWN  # Bond not entered: Unknown
    assert quote.selected is True and quote.internal_pfc_quote is False and quote.confidential

    edit = reverse("bid_grid_row", args=[bid.bid_id, "quotes", "LV-001"])
    base = {"item_id": "MP-0001", "bidder": "SAMPLE Mech Supply", "as_of": "2026-11-20",
            "original_amount": "10000", "original_attachment": quote_file.file_id,
            "tax": "500", "freight": "Known zero: SAMPLE FOB jobsite",
            "bond": "Not applicable: SAMPLE no bond required", "selected": "Y"}  # fmt: skip
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post(edit, base).status_code == 302
    quote.refresh_from_db()
    assert _t(quote, "leveled_amount").value == Decimal("10500")  # W: no adjustments = 0

    # Leveling: two separate adjustment rows, each with a basis.
    adj = reverse("bid_grid_new", args=[bid.bid_id, "level-adjustments"])
    with django_capture_on_commit_callbacks(execute=True):
        for adj_id, amount, basis in (
            ("ADJ-1", "750", "SAMPLE: T4 support count x unit cost"),
            ("ADJ-2", "-250", "SAMPLE: duplicate fittings removed"),
        ):
            r = client.post(adj, {"adj_id": adj_id, "level_id": "LV-001", "amount": amount,
                                  "description": f"SAMPLE {adj_id}", "basis": basis})  # fmt: skip
            assert r.status_code == 302
    quote.refresh_from_db()
    assert _t(quote, "leveled_amount").value == Decimal("11000")
    assert _t(quote, "original_amount").value == Decimal("10000")  # unchanged
    assert quote.original_attachment_id == quote_file.file_id
    assert LevelAdjustment.objects.filter(bid=bid, level_id="LV-001").count() == 2

    # The original amount and file cannot be changed on the grid ...
    for change in ({"original_amount": "9000"}, {"original_attachment": other_file.file_id}):
        r = client.post(edit, base | change)
        assert r.status_code == 400 and "never edited" in r.content.decode()
    # ... or below it.
    quote = QuoteLevel.objects.get(bid=bid, level_id="LV-001")
    setattr(quote, "original_amount", Tracked(Decimal(9000), Marker.NONE))  # noqa: B010
    with pytest.raises(OriginalQuoteEdit):
        quote.save()
    quote = QuoteLevel.objects.get(bid=bid, level_id="LV-001")
    assert _t(quote, "original_amount").value == Decimal("10000")

    # An Unknown adjustment makes the leveled amount Unknown (never 0); an adjustment
    # stays with its quote.
    adjustment = LevelAdjustment.objects.get(bid=bid, adj_id="ADJ-2")
    adj_grid = grids.GRIDS["level-adjustments"]
    grids.save_row(adj_grid, bid, team.estimator,
                   {"level_id": "LV-001", "basis": "SAMPLE: re-check"}, adjustment)  # fmt: skip
    quote.refresh_from_db()
    assert _t(quote, "leveled_amount").marker is Marker.UNKNOWN
    _quote(bid, team, "LV-002", quote_file.file_id)
    with pytest.raises(grids.GridInputError) as exc:
        grids.save_row(adj_grid, bid, team.estimator,
                       {"level_id": "LV-002", "basis": "SAMPLE", "amount": "1"},
                       LevelAdjustment.objects.get(bid=bid, adj_id="ADJ-2"))  # fmt: skip
    assert "level_id" in exc.value.errors
    grids.save_row(adj_grid, bid, team.estimator,
                   {"level_id": "LV-001", "basis": "SAMPLE", "amount": "-250",
                    "description": "SAMPLE ADJ-2"},
                   LevelAdjustment.objects.get(bid=bid, adj_id="ADJ-2"))  # fmt: skip

    # Export: the T7 headers in A–AC order; V–X from the adjustment rows, Y the formula.
    with django_capture_on_commit_callbacks(execute=True):
        r = client.get(reverse("bid_grid_export", args=[bid.bid_id, "quotes"]))
    lines = _csv(r)
    assert lines[0] == T7_HEADERS
    row = dict(zip(T7_HEADERS, lines[1], strict=True))
    assert row["Original Quote Amount"] == "10000" and row["Leveled Amount"] == "11000"
    assert row["Adjustment Description"] == "SAMPLE ADJ-1; SAMPLE ADJ-2"
    assert row["Adjustment Amount"] == "500"
    assert row["Adjustment Basis"].startswith("SAMPLE: T4 support count")
    assert row["Freight"] == "0 (Known zero)" and row["Bond"] == "Not applicable"
    assert row["SAM.gov Exclusion Check Date"] == "Not verified"  # unchecked
    assert row["Selected (Y/N)"] == "Y" and row["Item ID"] == "MP-0001"
    other = dict(zip(T7_HEADERS, lines[2], strict=True))
    assert other["Adjustment Amount"] == "0 (Known zero)" and other["Leveled Amount"] == "10500"
    assert DownloadLog.objects.get(file_ref=f"grid:T7:{bid.bid_id}").outcome == "Allowed"
    page = client.get(reverse("bid_grid", args=[bid.bid_id, "quotes"]),
                      {"sort": "-adj_amount"}).content.decode()  # fmt: skip
    assert "LV-001" in page  # a derived column is not sorted on (no error)
    form = client.get(edit).content.decode()
    assert (
        'name="sam_exclusion_check_date"' in form
        and "Not verified" not in form.split('name="sam_exclusion_check_date"')[1].split(">")[0]
    )


def test_b22_invitations_recorded_per_package(
    team: Team, django_capture_on_commit_callbacks: Commit
) -> None:
    """B22 Done when (7.9b B3): each invitation is a record per package with vendor, date,
    method and contact, the response (quoted, declined with reason, or no response) and
    the T7 quote received."""
    with django_capture_on_commit_callbacks(execute=True):
        bid = _bid(team, "SAMPLE-B22-2")
    quote_file = _file(bid, "SAMPLE quote.pdf", team.estimator)
    _quote(bid, team, "LV-001", quote_file.file_id)
    client = _client(team.estimator, team.estimator_secret)
    new = reverse("bid_grid_new", args=[bid.bid_id, "invitations"])
    rows = [
        ("INV-001", "SAMPLE 23 HVAC", "SAMPLE Mech Supply", "Quoted", "", "LV-001"),
        ("INV-002", "SAMPLE 23 HVAC", "SAMPLE Duct Co", "Declined", "SAMPLE: no capacity", ""),
        ("INV-003", "SAMPLE 22 Plumbing", "SAMPLE Pipe Co", "No response", "", ""),
        ("INV-004", "SAMPLE 22 Plumbing", "SAMPLE Valve Co", "", "", ""),
    ]
    with django_capture_on_commit_callbacks(execute=True):
        for inv, package, vendor, response, reason, quote in rows:
            r = client.post(new, {"invitation_id": inv, "package": package, "vendor": vendor,
                                  "invited_on": "2026-11-10", "method": "Email",
                                  "contact": "SAMPLE contact", "outreach_category": "SAMPLE SB",
                                  "response": response, "decline_reason": reason,
                                  "quote_id": quote})  # fmt: skip
            assert r.status_code == 302, r.content.decode()
    by_package = {
        p: sorted(SubInvitation.objects.filter(bid=bid, package=p).values_list("vendor", flat=True))
        for p in ("SAMPLE 23 HVAC", "SAMPLE 22 Plumbing")
    }
    assert by_package == {"SAMPLE 23 HVAC": ["SAMPLE Duct Co", "SAMPLE Mech Supply"],
                          "SAMPLE 22 Plumbing": ["SAMPLE Pipe Co", "SAMPLE Valve Co"]}  # fmt: skip
    assert SubInvitation.objects.get(
        bid=bid, invitation_id="INV-001"
    ).quote == QuoteLevel.objects.get(bid=bid, level_id="LV-001")

    grid = grids.GRIDS["invitations"]
    good = {"invitation_id": "INV-9", "package": "SAMPLE P", "vendor": "SAMPLE V",
            "invited_on": "2026-11-10"}  # fmt: skip
    for bad, column in (
        ({"response": "Declined"}, "decline_reason"),
        ({"response": "Maybe"}, "response"),
        ({"quote_id": "LV-404"}, "quote_id"),
        ({"package": ""}, "package"),
        ({"vendor": ""}, "vendor"),
        ({"invited_on": ""}, "invited_on"),
    ):
        with pytest.raises(grids.GridInputError) as exc:
            grids.save_row(grid, bid, team.estimator, good | bad)
        assert column in exc.value.errors, bad
    page = client.get(reverse("bid_grid", args=[bid.bid_id, "invitations"]),
                      {"f_package": "Plumbing"}).content.decode()  # fmt: skip
    assert "INV-003" in page and "INV-004" in page and "INV-001" not in page
    with django_capture_on_commit_callbacks(execute=True):
        lines = _csv(client.get(reverse("bid_grid_export", args=[bid.bid_id, "invitations"])))
    assert lines[0] == B3_HEADERS and len(lines) == 5
    assert dict(zip(B3_HEADERS, lines[2], strict=True))["Decline Reason"] == "SAMPLE: no capacity"


def test_b22_database_rules(team: Team) -> None:
    """The 7.4 / 7.9b keys and CHECKs hold below the grid; rows are never deleted."""
    bid = _bid(team, "SAMPLE-B22-3")
    other = _bid(team, "SAMPLE-B22-4")
    _items(other, team, "MP-0009")
    quote_file = _file(bid, "SAMPLE quote.pdf", team.estimator)
    foreign_file = _file(other, "SAMPLE foreign.pdf", team.estimator)
    quote = _quote(bid, team, "LV-001", quote_file.file_id)

    def level(**kw: Any) -> QuoteLevel:
        row = QuoteLevel(bid=bid, level_id="LV-X", as_of=date(2026, 11, 20),
                         original_attachment=quote_file, created_by=team.estimator)  # fmt: skip
        for name in _tracked_names():
            setattr(row, name, Tracked.unknown("SAMPLE"))
        for k, v in kw.items():
            setattr(row, k, v)
        row.save()
        return row

    with pytest.raises(IntegrityError), transaction.atomic():
        level(item_id="MP-0009")  # an item of another bid
        connection.check_constraints()
    with pytest.raises(OriginalQuoteEdit):
        level(original_attachment=foreign_file)
    adj = {"bid": bid, "adj_id": "A-1", "basis": "SAMPLE", "created_by": team.estimator}
    with pytest.raises(IntegrityError), transaction.atomic():
        row = LevelAdjustment(level_id="LV-404", **adj)
        setattr(row, "amount", Tracked.unknown("SAMPLE"))  # noqa: B010
        row.save()
        connection.check_constraints()
    with pytest.raises(IntegrityError), transaction.atomic():
        row = LevelAdjustment(level_id="LV-001", **(adj | {"basis": ""}))
        setattr(row, "amount", Tracked.unknown("SAMPLE"))  # noqa: B010
        row.save()
    inv = {"bid": bid, "package": "SAMPLE P", "vendor": "SAMPLE V",
           "invited_on": date(2026, 11, 10), "created_by": team.estimator}  # fmt: skip
    for i, bad in enumerate(({"response": "Declined"}, {"response": "Maybe"},
                             {"quote_id": "LV-404"}, {"package": ""})):  # fmt: skip
        with pytest.raises(IntegrityError), transaction.atomic():
            SubInvitation(invitation_id=f"I-{i}", **(inv | bad)).save()
            connection.check_constraints()
    with pytest.raises(BidDeleteRefused):
        quote.delete()


def _tracked_names() -> tuple[str, ...]:
    return ("original_amount", "freight", "tax", "bond", "leveled_amount")


def test_b22_double_recovery_quote_place(team: Team, quote_probe: None) -> None:
    """7.6 double recovery (B21a): T7 is the quote place. A selected quote prices Tax and
    Bond unless they are Not applicable or Known zero; quotes not selected price nothing."""
    bid = _bid(team, "SAMPLE-B22-5")
    quote_file = _file(bid, "SAMPLE quote.pdf", team.estimator)
    _save(bid, team, _row("MK-001", "Tax", "Fixed", "250"))
    _quote(bid, team, "LV-001", quote_file.file_id, selected="N")
    assert quotes.priced_in(bid) == set()
    assert "Tax" not in markups.double_recovery(bid).reasons[0]
    row = QuoteLevel.objects.get(bid=bid, level_id="LV-001")
    grids.save_row(grids.GRIDS["quotes"], bid, team.estimator,
                   {"as_of": "2026-11-20", "original_amount": "10000",
                    "original_attachment": str(quote_file.file_id), "tax": "500",
                    "bond": "Not applicable: SAMPLE", "selected": "Y"}, row)  # fmt: skip
    assert quotes.priced_in(bid) == {"Tax"}
    result = markups.double_recovery(bid)
    assert result.outcome is Outcome.FAILED
    assert result.reasons[0] == "Tax: priced in Quote, Indirect"
    markups.register_priced_in("Labor burden", lambda b: set())
    try:
        row = QuoteLevel.objects.get(bid=bid, level_id="LV-001")
        grids.save_row(grids.GRIDS["quotes"], bid, team.estimator,
                       {"as_of": "2026-11-20", "original_amount": "10000",
                        "original_attachment": str(quote_file.file_id),
                        "tax": "Known zero: SAMPLE tax on T6", "bond": "Not applicable: SAMPLE",
                        "selected": "Y"}, row)  # fmt: skip
        assert markups.double_recovery(bid).outcome is Outcome.PASSED
    finally:
        markups.register_priced_in("Labor burden", None)


def test_b22_quote_grid_pages_in_a_fixed_number_of_queries(team: Team) -> None:
    """11.6: the adjustment readers (V–X) are prefetched, not one query per row."""
    bid = _bid(team, "SAMPLE-B22-6")
    quote_file = _file(bid, "SAMPLE quote.pdf", team.estimator)
    grid = grids.GRIDS["quotes"]
    columns = [c for c in grid.columns if c.listed]

    def queries() -> int:
        with CaptureQueriesContext(connection) as ctx:
            for row in grids.page(grid, bid, {}).object_list:
                [grids.cell(row, c) for c in columns]
        return len(ctx.captured_queries)

    for i in range(2):
        _quote(bid, team, f"LV-{i:03}", quote_file.file_id)
        _adjust(bid, team, f"ADJ-{i}", f"LV-{i:03}", "100")
    few = queries()
    for i in range(2, 8):
        _quote(bid, team, f"LV-{i:03}", quote_file.file_id)
        _adjust(bid, team, f"ADJ-{i}", f"LV-{i:03}", "100")
    assert queries() == few


@pytest.mark.parametrize("who", ["outsider", "admin", "signed_out"])
def test_b22_only_the_bid_team_opens_the_quote_grids(team: Team, who: str) -> None:
    bid = _bid(team, f"SAMPLE-B22-{who}")
    if who == "signed_out":
        client = Client()
    else:
        role = Role.ADMINISTRATOR if who == "admin" else Role.USER
        user, secret = _account(f"b22-{who}", role=role)
        client = _client(user, secret)
    for key in ("quotes", "level-adjustments", "invitations"):
        for name in ("bid_grid", "bid_grid_new", "bid_grid_export"):
            r = client.get(reverse(name, args=[bid.bid_id, key]))
            assert r.status_code == (302 if who == "signed_out" else 403), (key, name)
    refused = DownloadLog.objects.filter(
        file_ref__in=[f"grid:T7:{bid.bid_id}", f"grid:B3:{bid.bid_id}"]
    )
    assert refused.count() == 3 and {r.outcome for r in refused} == {"Refused"}
