"""B45c2: the Purchasing workbook re-upload with edit preservation (design 9.5, 9.2a, 9.2b
"Import and export").

Done when:
- test_at_p2_edit_preservation (AT-P2: workbook re-upload keeps user-changed fields and
  locked quotes),
- test_at_p6_cross_bid_reference_rejected_on_import (AT-P6, import half: a Quote, citation
  or Exception naming an ID from another bid is rejected on workbook import).
Also: a conflicting edit keeps both values, Vendors!B2 kept or guarded, and the import reads
exactly the unlocked columns. SAMPLE data only.
"""

import io
from collections.abc import Mapping

import pytest
from openpyxl import load_workbook
from test_b18a_steps import Team
from test_b20a_estimate import team  # noqa: F401
from test_b43_vendors_quotes import _item
from test_b45b_costrules import _quote
from test_b45c1_export import _filled

from app.core.models import ChangeLog
from app.purchasing.contracts import ResearchAction, SearchMode
from app.purchasing.importfields import NEVER_IMPORTED, SPECS
from app.purchasing.models import (
    ExceptionLink,
    FieldBaseline,
    PurchasingException,
    PurchasingItem,
    PurchasingWorkbook,
    Quote,
    Vendor,
)
from app.purchasing.quotes import set_lock
from app.purchasing.vendors import INVALID_MODE, log_exception
from app.purchasing.workbook import export_workbook
from app.purchasing.workbookimport import (
    CONFLICT,
    OTHER_BID,
    PROPOSED,
    SOURCE,
    ImportRefused,
    import_workbook,
)
from app.purchasing.workbooksheets import all_sheets
from app.rules.tracked import Marker

pytestmark = pytest.mark.django_db


def _edit(data: bytes, sheet: str, rid: str, values: Mapping[str, str | None]) -> bytes:
    """Type into the row of a permanent ID (column A), the way a person edits in Excel."""
    book = load_workbook(io.BytesIO(data))
    ws = book[sheet]
    head = next(r for r in ws.iter_rows() if r[0].value in {s.ids[0] for s in SPECS.values()})
    at = {c.value: int(c.column or 0) for c in head}
    top = int(head[0].row or 0)
    row = next(int(r[0].row or 0) for r in ws.iter_rows(min_row=top + 1) if r[0].value == rid)
    for header, value in values.items():
        ws.cell(row=row, column=at[header]).value = value
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _b2(data: bytes, value: str | None) -> bytes:
    book = load_workbook(io.BytesIO(data))
    book["Vendors"]["B2"].value = value
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _logged(bid_id: object) -> list[ChangeLog]:
    return list(ChangeLog.objects.filter(source=SOURCE, bid_id=str(bid_id)))


def test_at_p2_edit_preservation(team: Team) -> None:  # noqa: F811
    bid, item, by = _filled(team, "SAMPLE-B45C2-P2")
    kept = _item(bid, by, "SAMPLE kept item")
    row = PurchasingItem.objects.get(bid=bid, item_id=kept)
    row.research_action, row.updated_by = ResearchAction.KEEP.value, team.manager
    row.save()
    set_lock(bid.bid_id, "QTE-0001", True, by=by)  # Keep this quote = Yes before the export
    first = export_workbook(bid.bid_id, by=by)
    later = PurchasingItem.objects.get(bid=bid, item_id=item)  # BidSuite changes a field
    later.trade, later.updated_by = "SAMPLE trade set in BidSuite", team.manager
    later.save()

    data = _edit(first.data, "Purchasing", item, {
        "Description": "SAMPLE valve, edited by a person", "User notes": "SAMPLE note",
        "Allowance/spares": "2", "Need-by date": "2027-03-01", "Long-lead": "Yes",
    })  # fmt: skip
    data = _edit(data, "Purchasing", kept, {"Description": "SAMPLE edit of a kept item"})
    data = _edit(data, "Quotes", "QTE-0001", {"Contact or department": "SAMPLE new contact"})
    data = _edit(data, "Quotes", "QTE-0002", {"Manufacturer": "SAMPLE Maker"})
    data = _edit(data, "Vendors", "VEN-0001", {"City": "SAMPLE City"})
    result = import_workbook(data, by=by, file_name=first.file_name)

    row = PurchasingItem.objects.get(bid=bid, item_id=item)
    assert row.description == "SAMPLE valve, edited by a person" and row.notes == "SAMPLE note"
    assert row.trade == "SAMPLE trade set in BidSuite"  # untouched cell: BidSuite's value kept
    allowance = getattr(row, "allowance_qty")  # noqa: B009
    assert allowance.value == 2 and allowance.marker is Marker.NONE
    assert allowance.source_ref and "user-entered" in allowance.source_ref
    assert Vendor.objects.get(bid=bid, vendor_id="VEN-0001").city == "SAMPLE City"
    assert Quote.objects.get(bid=bid, quote_id="QTE-0002").manufacturer == "SAMPLE Maker"
    owned = FieldBaseline.objects.get(bid=bid, sheet="purchasing", record_id=item,
                                      field="Description")  # fmt: skip
    assert owned.user_owned and owned.value == "SAMPLE valve, edited by a person"

    locked = Quote.objects.get(bid=bid, quote_id="QTE-0001")  # the locked quote is unchanged
    assert locked.keep_lock and locked.contact != "SAMPLE new contact"
    kept_row = PurchasingItem.objects.get(bid=bid, item_id=kept)
    assert kept_row.research_action == "Keep" and kept_row.description == "SAMPLE kept item"
    assert len(result.proposed) == 2  # the locked records' edits are proposed updates
    proposals = PurchasingException.objects.filter(bid=bid, description=PROPOSED)
    assert {p.issue_id for p in proposals} == set(result.proposed)
    links = ExceptionLink.objects.filter(bid=bid, issue_id__in=result.proposed)
    assert links.filter(record_type="Quote", record_id="QTE-0001").exists()
    assert not result.conflicts

    logged = _logged(bid.bid_id)  # every change in the change log with the file's hash
    assert logged and all(result.sha256 in r.reason for r in logged)
    assert any(r.field == "description" and r.new == row.description for r in logged)

    second = export_workbook(bid.bid_id, by=by)  # the next export keeps the user's values
    ws = load_workbook(io.BytesIO(second.data))["Agent Baseline"]
    lines = [tuple(c.value for c in r) for r in ws.iter_rows(min_row=2)]
    assert ("purchasing", item, "Description", "SAMPLE valve, edited by a person", "Yes") in lines
    again = import_workbook(second.data, by=by, file_name=second.file_name)
    assert again.applied == () and again.proposed == ()  # nothing changed, nothing to apply
    assert Quote.objects.get(bid=bid, quote_id="QTE-0001").keep_lock

    unlock = {"Keep this quote": "No", "Contact or department": "SAMPLE c"}
    unlocked = _edit(second.data, "Quotes", "QTE-0001", unlock)
    import_workbook(unlocked, by=by, file_name=second.file_name)  # unlocking applies the edit
    final = Quote.objects.get(bid=bid, quote_id="QTE-0001")
    assert not final.keep_lock and final.contact == "SAMPLE c"


def test_at_p6_cross_bid_reference_rejected_on_import(team: Team) -> None:  # noqa: F811
    bid, item, by = _filled(team, "SAMPLE-B45C2-P6")
    other, other_item, _ = _filled(team, "SAMPLE-B45C2-P6B")
    foreign_quote = _quote(other, other_item, by, slot=3, name="SAMPLE Supply Three")
    assert not Quote.objects.filter(bid=bid, quote_id=foreign_quote).exists()
    mine = log_exception(bid, team.manager, "SAMPLE issue")
    log_exception(other, team.manager, "SAMPLE other issue")
    foreign_issue = log_exception(other, team.manager, "SAMPLE other issue 2").issue_id
    assert not PurchasingException.objects.filter(bid=bid, issue_id=foreign_issue).exists()
    first = export_workbook(bid.bid_id, by=by)
    before = {(r.item_id, r.selected_quote_id, r.notes) for r in PurchasingItem.objects.all()}

    cases = [
        _edit(first.data, "Quotes", "QTE-0002", {"Quote ID": foreign_quote,
                                                 "Manufacturer": "SAMPLE"}),
        _edit(first.data, "Exceptions", mine.issue_id, {"Issue ID": foreign_issue,
                                                        "Owner": "SAMPLE"}),
        _edit(first.data, "Purchasing", item, {"Selected Quote ID": foreign_quote,
                                               "User notes": "SAMPLE"}),
    ]  # fmt: skip
    for data in cases:
        with pytest.raises(ImportRefused) as refused:
            import_workbook(data, by=by, file_name=first.file_name, bid_id=bid.bid_id)
        assert OTHER_BID in str(refused.value)
        assert any(foreign_quote in str(p) or foreign_issue in str(p)
                   for p in refused.value.problems)  # fmt: skip
    theirs = export_workbook(other.bid_id, by=by)  # the other bid's file, uploaded here
    with pytest.raises(ImportRefused, match="belongs to another bid"):
        import_workbook(theirs.data, by=by, file_name=theirs.file_name, bid_id=bid.bid_id)
    assert not _logged(bid.bid_id)  # nothing applied, never a new record
    assert {(r.item_id, r.selected_quote_id, r.notes) for r in PurchasingItem.objects.all()} \
        == before  # fmt: skip
    assert not Quote.objects.filter(bid=bid, quote_id=foreign_quote).exists()
    stale = _edit(first.data, "Purchasing", item, {"User notes": "SAMPLE"})
    export_workbook(bid.bid_id, by=by)
    with pytest.raises(ImportRefused, match="latest export"):  # an older file is refused
        import_workbook(stale, by=by, file_name=first.file_name)


def test_b45c2_conflict_keeps_both_values_and_holds(team: Team) -> None:  # noqa: F811
    bid, item, by = _filled(team, "SAMPLE-B45C2-C")
    first = export_workbook(bid.bid_id, by=by)
    row = PurchasingItem.objects.get(bid=bid, item_id=item)
    row.description, row.updated_by = "SAMPLE description per addendum", team.manager
    row.save()
    data = _edit(first.data, "Purchasing", item, {"Description": "SAMPLE person's description"})
    result = import_workbook(data, by=by, file_name=first.file_name)
    row = PurchasingItem.objects.get(bid=bid, item_id=item)
    assert row.description == "SAMPLE description per addendum" and row.hold
    (issue,) = result.conflicts
    exc = PurchasingException.objects.get(bid=bid, issue_id=issue)
    assert exc.description == CONFLICT and exc.hold
    assert "SAMPLE person's description" in exc.evidence
    assert "SAMPLE description per addendum" in exc.evidence  # both values kept
    assert ExceptionLink.objects.filter(bid=bid, issue_id=issue, record_type="Item",
                                        record_id=item).exists()  # fmt: skip


def test_b45c2_search_mode_kept_or_guarded(team: Team) -> None:  # noqa: F811
    bid, item, by = _filled(team, "SAMPLE-B45C2-S")
    first = export_workbook(bid.bid_id, by=by)
    data = _edit(_b2(first.data, None), "Purchasing", item, {"User notes": "SAMPLE"})
    result = import_workbook(data, by=by, file_name=first.file_name)
    assert result.search_mode is None
    assert PurchasingException.objects.filter(bid=bid, description=INVALID_MODE).count() == 1
    assert PurchasingWorkbook.objects.get(bid=bid).search_mode == SearchMode.PRIORITIZE.value
    assert PurchasingItem.objects.get(bid=bid, item_id=item).notes == "SAMPLE"  # rest goes on
    second = export_workbook(bid.bid_id, by=by)
    result = import_workbook(_b2(second.data, SearchMode.LIST_ONLY.value), by=by,
                             file_name=second.file_name)  # fmt: skip
    assert result.search_mode is SearchMode.LIST_ONLY
    assert PurchasingWorkbook.objects.get(bid=bid).search_mode == SearchMode.LIST_ONLY.value
    with pytest.raises(ImportRefused, match="Yes or No"):
        bad = _edit(second.data, "Purchasing", item, {"Long-lead": "SAMPLE maybe"})
        import_workbook(bad, by=by, file_name=second.file_name)


def test_b45c2_reads_exactly_the_unlocked_columns(team: Team) -> None:  # noqa: F811
    bid, _, _ = _filled(team, "SAMPLE-B45C2-U")
    for built in all_sheets(bid.bid_id):
        sheet = built.sheet
        editable = {h for i, h in enumerate(sheet.headers) if i not in sheet.read_only}
        if sheet.key in NEVER_IMPORTED:
            assert not editable
        else:
            assert editable == set(SPECS[sheet.key].fields), sheet.key
