"""B38a: the seven-sheet takeoff workbook export (design 8.5, 8.7 "The downloaded workbook").

Done when: the workbook opens with live formulas (test_done_when_workbook_has_live_formulas)
and they give BidSuite's numbers (test_done_when_formulas_recalculate). Excel is not available
in the test workspace: the file is recalculated by LibreOffice in headless mode, which opens
.xlsx files as Excel does; that test skips where LibreOffice is not installed. SAMPLE drawings
are made by WeasyPrint (B34/B35a helpers); nothing is real bid data.
"""

import io
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b36_detail import _run
from test_b37_qa import _answer_all, _rfi

from app.estimating.models import Bid, BidCategory
from app.exports.xlsx import read_workbook
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import waste, workbook
from app.takeoff.detail import change_line, purchase_quantity, quantity_with_waste, save_line
from app.takeoff.intake import add_package
from app.takeoff.models import DetailLine

SHEETS = ["Instructions", "Summary", "Sheet Register", "Takeoff Detail", "Quote Packages",
          "Assumptions", "RFIs and Clarifications", "QA Checks", "Lists", "_bidsuite"]  # fmt: skip


def _n(value: str, marker: Marker = Marker.NONE) -> Tracked:
    return Tracked(Decimal(value), marker, source_ref="SAMPLE entry")


def _bid(people: Team) -> tuple[Bid, DetailLine, DetailLine]:
    """A SAMPLE bid: a 15 LF measured run (waste 0.05, 20 LF sticks) and an Unknown line."""
    run = _run(people)
    bid = run.bid
    _answer_all(bid, people)
    add_package(bid, prefix="MECH", scope_description="SAMPLE mechanical piping",
                inclusions="SAMPLE supports", exclusions="SAMPLE insulation",
                by=people.manager)  # fmt: skip
    waste.set_factor(bid, package="MECH", unit="LF", waste=_n("0.05"), by=people.manager)
    change_line(run, by=people.manager, values={
        "waste": _n("0.05"), "units_per_purchase": _n("20", Marker.NOT_VERIFIED),
        "purchase_unit": "STICK",
    })  # fmt: skip
    _rfi(bid, people, "RFI-SAMPLE-38")
    hidden = save_line(bid, package="MECH", description="SAMPLE run hidden behind a wall",
                       method="Counted", unit="LF", raw_quantity=Tracked.unknown("SAMPLE"),
                       confidence="Low", waste=_n("0.05"), by=people.manager,
                       texts={"linked_rfi_id": "RFI-SAMPLE-38"})  # fmt: skip
    return bid, DetailLine.objects.get(pk=run.pk), hidden


def _rows(ws: Any) -> list[tuple[Any, ...]]:
    """The data rows below the header (unlocked input cells below them are empty)."""
    return [r for r in ws.iter_rows(min_row=2, values_only=True) if any(v is not None for v in r)]


def _edge(ws: Any, name: str) -> Any:
    """The centre part of a sheet's print header or footer (the marking banner)."""
    return getattr(ws, name).center


def _recalculated(data: bytes, tmp: Path) -> Any:
    """The workbook as LibreOffice (headless) opens, recalculates and saves it."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice is None:
        pytest.skip("LibreOffice is not installed")
    source = tmp / "in" / "Takeoff_SAMPLE.xlsx"
    source.parent.mkdir()
    source.write_bytes(data)
    out = tmp / "out"
    subprocess.run(  # noqa: S603 (fixed arguments, SAMPLE file)
        [soffice, f"-env:UserInstallation=file://{tmp}/profile", "--headless", "--calc",
         "--convert-to", "xlsx", "--outdir", str(out), str(source)],
        check=True, capture_output=True, timeout=180,
    )  # fmt: skip
    return load_workbook(out / source.name, data_only=True)


@pytest.mark.django_db
def test_done_when_workbook_has_live_formulas(team: Team) -> None:  # noqa: F811
    bid, run, hidden = _bid(team)
    data = workbook.export_workbook(bid, team.manager.username)
    book = load_workbook(io.BytesIO(data))
    assert book.sheetnames == SHEETS
    detail = book["Takeoff Detail"]
    assert [c.value for c in detail[1]] == list(workbook.DETAIL_HEADERS)
    assert detail["A2"].value == run.item_id and detail["O2"].value == 15
    assert detail["S2"].value == workbook.S_FORMULA.format(r=2)  # a live formula, not a value
    assert detail["V2"].value == workbook.V_FORMULA.format(r=2)
    assert detail["U2"].comment.text == "Not verified"
    assert detail["O3"].value == "Unknown"  # never 0 (5.1)
    assert detail["S203"].value == workbook.S_FORMULA.format(r=203)  # blank rows for hand entry
    packages = book["Quote Packages"]
    assert packages["G2"].value.startswith("=IFERROR(INDEX('Takeoff Detail'!$S$2:$S$203,")
    assert packages["M2"].value is None and packages["N2"].value.startswith('=IF(M2="",""')


@pytest.mark.django_db
def test_done_when_formulas_recalculate(team: Team, tmp_path: Path) -> None:  # noqa: F811
    """The live formulas give BidSuite's numbers when a spreadsheet program recalculates them
    (LibreOffice headless; skipped where it is not installed, as on the GitHub runner)."""
    bid, run, hidden = _bid(team)
    book = load_workbook(io.BytesIO(workbook.export_workbook(bid, team.manager.username)))
    detail, packages = book["Takeoff Detail"], book["Quote Packages"]
    detail["O10"], detail["R10"], detail["U10"] = 10, Decimal("0.1"), 4  # a hand-entered row
    packages["M2"] = Decimal("12.5")  # a unit price typed by the supplier
    edited = io.BytesIO()
    book.save(edited)
    calc = _recalculated(edited.getvalue(), tmp_path)
    detail, packages = calc["Takeoff Detail"], calc["Quote Packages"]
    s, v = quantity_with_waste(run), purchase_quantity(run)
    assert (s.value, v.value) == (Decimal("15.75"), Decimal(1))
    assert Decimal(str(detail["S2"].value)) == s.value and detail["V2"].value == 1
    assert detail["S3"].value == "Unknown" and detail["V3"].value == "Unknown"
    assert hidden.item_id == detail["A3"].value
    assert Decimal(str(detail["S10"].value)) == Decimal(11) and detail["V10"].value == 3
    assert detail["S11"].value in (None, "")  # an empty row stays empty
    assert Decimal(str(packages["G2"].value)) == s.value and packages["J2"].value == 1
    assert Decimal(str(packages["N2"].value)) == Decimal("12.5")
    assert packages["G3"].value == "Unknown" and packages["N3"].value in (None, "")


@pytest.mark.django_db
def test_protected_with_filters_and_bidsuite_sheet(team: Team) -> None:  # noqa: F811
    bid, run, _hidden = _bid(team)
    data = workbook.export_workbook(bid, team.manager.username)
    book = load_workbook(io.BytesIO(data))
    for ws in book.worksheets:
        assert ws.protection.sheet, ws.title
    detail = book["Takeoff Detail"]
    assert detail.freeze_panes == "B2" and detail.auto_filter.ref.startswith("A1:Z")
    assert detail["A1"].protection.locked and detail["S2"].protection.locked
    assert detail["V150"].protection.locked and detail["Z2"].protection.locked
    assert not detail["O2"].protection.locked and not detail["A150"].protection.locked
    assert not book["Quote Packages"]["M2"].protection.locked
    assert book["Quote Packages"]["N2"].protection.locked
    assert book["Summary"]["B2"].protection.locked and book["QA Checks"]["C2"].protection.locked
    lists = {str(dv.sqref).split(":")[0] for dv in detail.data_validations.dataValidation}
    # no cost-code list loaded: no dropdown; O2 and R2 are the 8.3a guards (B109f)
    assert lists == {"N2", "P2", "W2", "D2", "O2", "R2"}
    assert book["Lists"]["A1"].value == "Method" and book["Lists"]["D2"].value == "MECH"

    info = book["_bidsuite"]
    assert info.sheet_state == "hidden" and info.protection.sheet
    meta = read_workbook(data).meta
    assert meta["kind"] == "takeoff-workbook" and meta["bid_ref"] == str(bid.bid_id)
    assert meta["template_version"] == "1" and meta["exported_by"] == team.manager.username
    assert meta["exported_at"] and meta["sheet:Takeoff Detail"] == "takeoff-detail"
    row = tuple("" if c.value is None or str(c.value).startswith("=") else str(c.value)
                for c in detail[2])  # fmt: skip
    assert meta[f"row:{run.item_id}"] == workbook.fingerprint(row)
    assert len([k for k in meta if k.startswith("row:")]) == 2


@pytest.mark.django_db
def test_label_notice_and_prefilled_sheets(team: Team) -> None:  # noqa: F811
    bid, run, hidden = _bid(team)
    book = load_workbook(io.BytesIO(workbook.export_workbook(bid, team.manager.username)))
    summary = {r[0]: r[1] for r in _rows(book["Summary"])}
    assert summary["Label"] == "DRAFT, NOT READY FOR QUOTING"  # easy-to-miss unanswered
    blockers = [r[1] for r in _rows(book["Summary"]) if r[0] == "Blocker"]
    assert blockers and all(b for b in blockers)
    assert summary["Notice"].startswith("Quantities are AI-assisted")
    assert summary["Total MECH (LF)"] == "15.7500 known + 1 Unknown"
    assert summary["Open RFIs"] == "1" and summary["Low-confidence lines"] == "1"
    assert summary["Scope included"] is None  # intake opened, scope not typed (blank cell)

    rfis = _rows(book["RFIs and Clarifications"])
    assert [r[0] for r in rfis] == ["RFI-SAMPLE-38"]
    assumptions = _rows(book["Assumptions"])
    assert ("Waste factor", "MECH / LF", "0.05", waste.SOURCE) in assumptions
    assert sum(1 for r in assumptions if r[0] == "Intake answer") == 9
    qa_rows = _rows(book["QA Checks"])
    assert [r[0] for r in qa_rows][:14] == [str(n) for n in range(1, 15)]
    assert qa_rows[14][0] == "Code"  # B64c: the easy-to-miss answer rows follow
    register = _rows(book["Sheet Register"])
    assert len(register) == 1 and register[0][7] == "Pass" and register[0][6] == "Vector"
    assert book["Instructions"]["B7"].value.startswith("Quantities are AI-assisted")
    assert book["Takeoff Detail"]["X3"].value == hidden.linked_rfi_id == "RFI-SAMPLE-38"
    assert run.remeasure is False and book["Takeoff Detail"]["Z2"].value is None


@pytest.mark.django_db
def test_marked_bid_carries_the_banner(team: Team) -> None:  # noqa: F811
    """4C (CUI marking guide 2026-12-09): the banner is centred in bold capitals at the top
    and bottom of every printed sheet and on the Instructions sheet's first row; none on an
    unmarked bid."""
    bid, _run_line, _hidden = _bid(team)
    plain = load_workbook(io.BytesIO(workbook.export_workbook(bid, team.manager.username)))
    assert all(_edge(ws, "oddHeader").text is None for ws in plain.worksheets)
    for category in (InformationCategory.CUI, InformationCategory.EXPORT_CONTROLLED):
        BidCategory.objects.create(bid=bid, category=category.value, created_by=team.manager)
    book = load_workbook(io.BytesIO(workbook.export_workbook(bid, team.manager.username)))
    text = "CUI / Export-controlled"
    for ws in book.worksheets:
        header, footer = _edge(ws, "oddHeader"), _edge(ws, "oddFooter")
        assert header.text == footer.text == text.upper(), ws.title
        assert header.font == footer.font == "-,Bold", ws.title
    assert (book["Instructions"]["A2"].value, book["Instructions"]["B2"].value) == (
        "Marking",
        text,
    )
