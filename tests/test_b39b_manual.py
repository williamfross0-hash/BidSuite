"""B39b: manual takeoff entry, part 1 (design 8.7a, 8.2): dimension calculator, manual line
service and the one-line form.

Done when: AT-T26 passes (test_at_t26_dimension_calculator), and AT-T25 and AT-T27 pass for
the line form (test_at_t25_manual_line_form, test_at_t27_manual_source_on_the_form); the
grid and the bid's Takeoff page are B39c. SAMPLE drawings come from the B34/B35a helpers.
"""

import io
from decimal import Decimal

import openpyxl
import pytest
from django.test import Client
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b34_takeoff import team  # noqa: F401
from test_b35a_measure import METRIC_PLAN, PLAN, _pts, _register, _save, _sheet
from test_b51c_pages import _refused_to_others

from app.core.models import ChangeLog
from app.estimating.models import Bid, Rfi
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import intake, qa
from app.takeoff.detail import LineRefused, line_from_measurement
from app.takeoff.dimcalc import FormulaRefused, work_out
from app.takeoff.manual import save_manual
from app.takeoff.models import DetailLine, LineEntry
from app.takeoff.workbook import export_workbook


def _q(line: DetailLine) -> Tracked:
    value: Tracked = getattr(line, "raw_quantity")  # noqa: B009
    return value


def _rfi(bid: Bid, people: Team, rfi_id: str = "RFI-SAMPLE-39") -> None:
    rfi = Rfi(bid=bid, rfi_id=rfi_id, origin="Takeoff", question="SAMPLE length?",
              created_by=people.manager)  # fmt: skip
    setattr(rfi, "impact_price", Tracked.unknown("SAMPLE"))  # noqa: B010
    rfi.save()


def _bid(people: Team, units: str = "Imperial", *prefixes: str) -> Bid:
    """The SAMPLE-B35 bid with one sheet whose scale check passed, the intake open and
    the given quote packages (MECH when none is named)."""
    sheet = _sheet(people, METRIC_PLAN if units == "Metric" else PLAN, metric=units == "Metric")
    bid = sheet.bid
    intake.open_intake(bid, units=units, by=people.estimator)
    for prefix in prefixes or ("MECH",):
        intake.add_package(bid, prefix=prefix, scope_description=f"SAMPLE {prefix}",
                           by=people.manager)  # fmt: skip
    return bid


def _manual(bid: Bid, people: Team, **kw: object) -> DetailLine:
    values: dict[str, object] = {
        "package": "MECH", "description": "SAMPLE 2\" pipe", "method": "Written Dimension",
        "unit": "LF", "confidence": "High", "source_document": "SAMPLE spec 23 21 13",
        "source_reason": "SAMPLE length written in the spec", **kw,
    }  # fmt: skip
    return save_manual(bid, by=people.estimator, **values)  # type: ignore[arg-type]


def _form(**changes: str) -> dict[str, str]:
    return {
        "package": "MECH", "description": "SAMPLE 2\" pipe", "method": "Written Dimension",
        "unit": "LF", "confidence": "High", "formula": "", "quantity": "", "quantity_m": "",
        "quantity_reason": "", "sheet": "", "source_document": "SAMPLE owner quantity list",
        "source_reason": "SAMPLE owner list item 4", "waste": "", "units_per_purchase": "",
        **changes,
    }  # fmt: skip


def _url(bid: Bid, item_id: str = "") -> str:
    if item_id:
        return reverse("takeoff_line", args=[bid.bid_id, item_id])
    return reverse("takeoff_line_new", args=[bid.bid_id])


def _post(client: Client, bid: Bid, form: dict[str, str], item_id: str = "") -> tuple[int, str]:
    response = client.post(_url(bid, item_id), form)
    if response.status_code == 302:
        return 302, response["Location"]
    return response.status_code, response.content.decode()


@pytest.mark.django_db
def test_at_t26_dimension_calculator(team: Team) -> None:  # noqa: F811
    # feet and inches, decimal feet, counts, products and sums with Decimal arithmetic
    cases = [
        ("12'-6\"", "LF", "12.5000"), ("12.5'", "LF", "12.5000"), ("12' 6 1/2\"", "LF", "12.5417"),
        ("4 x 12'-6\"", "LF", "50.0000"), ("12'-6\" + 3'", "LF", "15.5000"),
        ("10' x 12'", "SF", "120.0000"), ("20' x 30' x 6\"", "CY", "11.1111"),  # ÷ 27
        ("4 x 25", "LF", "100.0000"), ("0.1 + 0.2", "LF", "0.3000"),
    ]  # fmt: skip
    for expression, unit, expected in cases:
        worked = work_out(expression, unit, metric=False)
        assert (worked.quantity.value, worked.quantity.marker) == (Decimal(expected), Marker.NONE)
        assert isinstance(worked.quantity.value, Decimal)
    assert work_out("3.5 m x 450 mm", "M2", metric=True).quantity.value == Decimal("1.5750")
    assert work_out("2 m x 3 m x 500 mm", "M3", metric=True).quantity.value == Decimal("3.0000")
    # an unreadable expression is refused with the reason
    for bad, unit, metric, why in [
        ("12 apples", "LF", False, "cannot read"),
        ("(3 + 4)", "LF", False, "only \\+ and x"),
        ("3 m", "M", False, "metric bid"),
        ("12'", "M", True, "metric bid"),
        ("12' x 3'", "LF", False, "LF needs 1"),
        ("", "LF", False, "empty"),
        ("10' x", "LF", False, "nothing on one side"),
        ("3'", "EA", False, "no dimensions"),
    ]:
        with pytest.raises(FormulaRefused, match=why):
            work_out(bad, unit, metric=metric)
    # an Unknown dimension makes the quantity Unknown
    assert work_out("12' x Unknown", "SF", metric=False).quantity.marker is Marker.UNKNOWN

    # on a line: the expression is stored and worked out again on save
    bid = _bid(team)
    line = _manual(bid, team, formula="4 x 12'-6\"")
    assert (line.formula, _q(line).value) == ("4 x 12'-6\"", Decimal("50.0000"))
    line = _manual(bid, team, formula="4 x 12'-6\" + 10'", line=line)
    assert _q(DetailLine.objects.get(pk=line.pk)).value == Decimal("60.0000")
    with pytest.raises(LineRefused, match="does not match the formula"):
        _manual(bid, team, formula="2 x 10'", quantity=Tracked(Decimal(25), Marker.NONE))
    with pytest.raises(LineRefused, match="formula refused: cannot read"):
        _manual(bid, team, formula="ten feet")
    # an Unknown dimension: the quantity is Unknown, and so needs an RFI (8.2)
    with pytest.raises(LineRefused, match="needs a linked RFI"):
        _manual(bid, team, formula="2 x Unknown")
    _rfi(bid, team)
    unknown = _manual(bid, team, formula="2 x Unknown", texts={"linked_rfi_id": "RFI-SAMPLE-39"})
    assert _q(unknown).marker is Marker.UNKNOWN and unknown.formula == "2 x Unknown"


@pytest.mark.django_db
def test_at_t26_metric_bid_dimensions(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "Metric")
    line = _manual(bid, team, unit="M3", formula="2 m x 3 m x 500 mm")
    assert _q(line).value == Decimal("3.0000")
    with pytest.raises(LineRefused, match="metric bid"):
        _manual(bid, team, unit="M", formula="12'-6\"")


@pytest.mark.django_db
def test_at_t25_manual_line_form(team: Team) -> None:  # noqa: F811
    bid = _bid(team, "Imperial", "MECH", "PLMB")
    client = _client(team.estimator, team.estimator_secret)
    page = client.get(_url(bid)).content.decode()
    # the package list starts blank with two packages
    assert '<option value="">- Choose a package -</option>' in page
    assert "selected" not in page.split('name="package"')[1].split("</select>")[0]
    for label in ("Cost Code", "System", "Size", "Material/Spec Ref", "Schedule/Class/Rating",
                  "Detail", "Location", "Formula or Dimensions", "Raw Quantity", "Unit",
                  "Waste %", "Purchase Unit", "Units per Purchase Unit", "Confidence",
                  "Linked RFI ID", "Notes", "Method", "Sheet", "Parent Item ID"):  # fmt: skip
        assert label in page, label
    # a manual line gets a permanent Item ID and appears in Takeoff Detail, QA and the workbook
    status, where = _post(
        client, bid, _form(formula="3 x 20'", confidence="Low", system="SAMPLE PG")
    )
    assert status == 302, where
    line = DetailLine.objects.get(bid=bid, description='SAMPLE 2" pipe')
    assert line.item_id == "MECH-0001" and where.endswith(f"/lines/{line.item_id}/?saved=1")
    assert (_q(line).value, line.formula, line.system) == (
        Decimal("60.0000"),
        "3 x 20'",
        "SAMPLE PG",
    )
    assert LineEntry.objects.get(line=line).way == "Manual entry"
    low = next(r for r in qa.run(bid).rows if r.name == qa.LOW)
    assert any(line.item_id in d for d in low.details)
    ws = openpyxl.load_workbook(io.BytesIO(export_workbook(bid, "sample")))["Takeoff Detail"]
    assert line.item_id in [c.value for c in ws["A"]]
    shown = client.get(where).content.decode()
    assert "Saved as MECH-0001" in shown and "Manual entry" in shown
    # saved again from the form: same Item ID, formula worked out again
    status, _ = _post(client, bid, _form(formula="3 x 20' + 5'", confidence="Low"), line.item_id)
    assert status == 302
    line.refresh_from_db()
    assert (line.item_id, _q(line).value) == ("MECH-0001", Decimal("65.0000"))
    # a Scaled line is refused unless its sheet passed the scale check
    unchecked = _register(team, PLAN)  # same bid, no scale check
    checked = bid.sheets.exclude(pk=unchecked.pk).first()
    assert checked is not None
    status, html = _post(
        client, bid, _form(method="Scaled", quantity="12", sheet=str(unchecked.pk))
    )
    assert status == 400 and "no scale check yet" in html
    status, _ = _post(client, bid, _form(method="Scaled", quantity="12", sheet=str(checked.pk)))
    assert status == 302
    # a missing quantity is accepted only as Unknown with an RFI, never blank or 0
    status, html = _post(client, bid, _form())
    assert status == 400 and "enter the quantity or a formula" in html
    status, html = _post(client, bid, _form(quantity="0"))
    assert status == 400 and "never 0" in html
    status, html = _post(client, bid, _form(quantity_m="Unknown"))
    assert status == 400 and "needs a linked RFI" in html
    _rfi(bid, team)
    status, _ = _post(client, bid, _form(quantity_m="Unknown", linked_rfi_id="RFI-SAMPLE-39"))
    assert status == 302
    # with one package it is chosen at the start (B18a bid SAMPLE-B35 has two here)
    _refused_to_others(team, _url(bid), _form())


@pytest.mark.django_db
def test_one_package_is_chosen_at_the_start(team: Team) -> None:  # noqa: F811
    bid = _bid(team)
    page = _client(team.estimator, team.estimator_secret).get(_url(bid)).content.decode()
    assert '<option value="MECH" selected>' in page


@pytest.mark.django_db
def test_at_t27_manual_source_on_the_form(team: Team) -> None:  # noqa: F811
    bid = _bid(team)
    client = _client(team.estimator, team.estimator_secret)
    # neither a sheet nor another document and reason: refused
    for form in (_form(quantity="10", source_document="", source_reason=""),
                 _form(quantity="10", source_reason="")):  # fmt: skip
        status, html = _post(client, bid, form)
        assert status == 400 and "cite a registered drawing sheet" in html
    # another document with a reason, no sheet: saved, capped at Medium
    status, _ = _post(client, bid, _form(quantity="10"))
    assert status == 302
    line = DetailLine.objects.get(bid=bid)
    entry = LineEntry.objects.get(line=line)
    assert (line.confidence, line.sheet_id, entry.source_document, entry.source_reason) == (
        "Medium",
        None,
        "SAMPLE owner quantity list",
        "SAMPLE owner list item 4",
    )
    # a sheet and detail: High stays High, the line shows its source reference
    sheet = bid.sheets.first()
    assert sheet is not None
    status, where = _post(client, bid, _form(quantity="4", method="Counted", unit="EA",
                                             sheet=str(sheet.pk), detail="5"))  # fmt: skip
    assert status == 302
    on_sheet = DetailLine.objects.get(bid=bid, unit="EA")
    assert (on_sheet.confidence, on_sheet.sheet_id, on_sheet.detail) == ("High", sheet.pk, "5")
    assert f"Sheet {on_sheet.sheet_ref}, detail 5" in client.get(where).content.decode()
    # every manual save is change-logged with source Manual entry and the user
    logged = ChangeLog.objects.filter(record_type="takeoff.DetailLine", record_id=str(line.pk))
    assert logged.exists()
    assert {(r.source, r.person) for r in logged} == {("Manual entry", str(team.estimator.pk))}
    assert ChangeLog.objects.filter(record_type="takeoff.LineEntry", source="Manual entry").exists()


@pytest.mark.django_db
def test_measured_lines_record_how_and_stay_off_the_form(team: Team) -> None:  # noqa: F811
    sheet = _sheet(team)
    m = _save(sheet, team, "Count", {"marks": _pts((5, 5))}, description="SAMPLE valve")
    line = line_from_measurement(m, confidence="High", by=team.manager)
    assert LineEntry.objects.get(line=line).way == "Measured on screen"
    intake.open_intake(sheet.bid, units="Imperial", by=team.estimator)
    with pytest.raises(LineRefused, match="not entered by hand"):
        _manual(sheet.bid, team, quantity=Tracked(Decimal(2), Marker.NONE), line=line)
