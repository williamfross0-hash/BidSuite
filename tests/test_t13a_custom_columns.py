"""T13a (design 8.9.4 Custom takeoff columns; the first part of AT-T42): formulas, the company's
columns, choices from a CSV file and each bid's own copy. SAMPLE data only."""

from decimal import Decimal
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b34_takeoff import team as team
from test_b37_qa import _answer_all

from app.core import costcodes
from app.core.companysettings import SettingRefused
from app.core.models import ChangeLog
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import customcolumns, formulas, intake, toolsets
from app.takeoff.customcolumns import ColumnRefused
from app.takeoff.formulas import FormulaRefused
from app.takeoff.models import (
    BidTakeoffColumns,
    BidToolSet,
    TakeoffColumnsVersion,
    ToolSetChangeRefused,
)

PAGE = "/administration/company/takeoff-columns/"
COVERAGE: dict[str, Any] = {"name": "Coverage", "kind": "Number"}
GALLONS: dict[str, Any] = {"name": "Gallons", "kind": "Formula", "formula": "Quantity / Coverage"}
PAINT: dict[str, Any] = {"name": "Paint", "kind": "Choice", "choices": [
    {"item": "SAMPLE primer", "number": "350"}, {"item": "SAMPLE enamel", "package": "PIPE"},
]}  # fmt: skip


def _n(value: str) -> Tracked:
    return Tracked(Decimal(value), Marker.NONE)


def _work(text: str, **values: Tracked) -> Tracked:
    return formulas.parse(text).evaluate({k.replace("_", " "): v for k, v in values.items()})


def test_t13a_a_formula_is_worked_out_in_decimal() -> None:
    area = {"area": _n("1000"), "coverage": _n("32")}
    assert _work("Area / Coverage", **area) == _work("AREA/coverage", **area)
    assert _work("Area / Coverage", **area).value == Decimal("31.25")
    assert _work("1,000 / 32").value == Decimal("31.25")
    for text, answer in (
        ("1 + 2 * 3", "7"), ("(1 + 2) * 3", "9"), ("10 - 4 - 3", "3"), ("2 ^ 3 ^ 2", "512"),
        ("-2 ^ 2", "-4"), ("(-2) ^ 2", "4"), ("2 ^ -1", "0.5"), ("0.1 + 0.2", "0.3"),
        ("1 / 3", "0.3333"), ("2 / 3", "0.6667"), ("- - 2", "2"), (".5 * 1,250.5", "625.25"),
        ("4 ^ 0.5", "2"), ("8 / 4 / 2", "1"),
    ):  # fmt: skip
        assert _work(text).value == Decimal(answer), text
    # money words are refused whole, so a grate is not a rate
    assert _work("Floor grate * 2", floor_grate=_n("3")).value == Decimal(6)
    for name in ("Unit price", "UnitPrice", "unit_cost", "Labor rates", "RATE", "$ each"):
        assert formulas.forbidden(name), name
    for name in ("Floor grate", "Separate", "Costa", "Operated"):
        assert not formulas.forbidden(name), name
    # a name may be several words; a value that is Not verified keeps the result Not verified
    unsure = Tracked(Decimal(3), Marker.NOT_VERIFIED)
    assert (
        _work("Coats of paint * 2", coats_of_paint=unsure)
        == Tracked(Decimal(6), Marker.NOT_VERIFIED, "calculated").rounded()
    )


def test_t13a_unknown_never_becomes_zero() -> None:
    blank = Tracked.unknown("SAMPLE")
    for text, values in (
        ("Area / Coverage", {"area": _n("1000")}),  # Coverage not entered
        ("Area * 0", {"area": blank}),
        ("0 ^ Area", {"area": blank}),
        ("Area / Coverage", {"area": _n("1000"), "coverage": _n("0")}),
        ("1 / (2 - 2)", {}), ("0 ^ -1", {}), ("0 ^ 0", {}), ("(-8) ^ 0.5", {}),
        ("9 ^ 999 ^ 1", {}), ("9 ^ 9 ^ 9", {}), ("9 ^ 900 * 9 ^ 900", {}),
        ("Area * 2", {"area": Tracked.not_applicable("SAMPLE")}),
        ("Area ^ 2", {"area": Tracked.not_applicable("SAMPLE")}),
    ):  # fmt: skip
        found = _work(text, **values)
        assert found.marker is Marker.UNKNOWN and found.reason, text


def test_t13a_a_formula_never_holds_money_or_what_it_cannot_read() -> None:
    for text, says in (
        ("Quantity * Unit cost", "contains cost"), ("Quantity * PRICE", "contains price"),
        ("Labor rate * 2", "contains rate"), ("$5 * Quantity", "a currency sign"),
        ("5 * €", "a currency sign"), ("", "enter the formula"), ("2 +", "missing before the end"),
        ("(2 + 3", "not closed"), ("2 3", "operator is missing"), ("2 (3)", "operator is missing"),
        ("2 + )", "missing before"), ("1,00 + 2", "cannot be read at"), ("a.b", "cannot be read"),
        ("__import__('os')", "cannot be read"), ("2 % 1", "cannot be read"),
        ("(" * 60 + "1" + ")" * 60, "too many brackets"), ("1^" * 60 + "1", "too many powers"),
        ("1+" * 200 + "1", "300 characters"),
    ):  # fmt: skip
        with pytest.raises(FormulaRefused, match=says):
            formulas.parse(text)
    assert formulas.rename("(Area + 1) / area", "AREA", "Floor") == "(Floor + 1) / Floor"


def test_t13a_what_a_column_may_be() -> None:
    columns = [COVERAGE, GALLONS, PAINT, {"name": "Checked", "kind": "Checkmark"}]
    assert customcolumns.clean_columns(columns) == columns
    for wrong, says in (
        ({"name": "Unit price", "kind": "Number"}, "contains price"),
        ({"name": "Quantity", "kind": "Number"}, "already"),
        ({"name": "location", "kind": "Text"}, "already"),
        ({"name": "2nd", "kind": "Text"}, "a letter first"),
        ({"name": "Area/2", "kind": "Text"}, "letters, digits"),
        ({"name": "Done", "kind": "Money"}, "choose its kind"),
        ({"name": "coverage", "kind": "Text"}, "two columns are named"),
        ({"name": "Paint 2", "kind": "Choice"}, "at least one choice"),
        ({**GALLONS, "name": "Pails", "formula": "Gallons / 5"}, "uses gallons, which is not"),
        ({**GALLONS, "name": "Pails", "formula": "Checked * 5"}, "uses checked"),
        ({**COVERAGE, "name": "Pails", "formula": "1"}, "only a Formula column"),
        ({**COVERAGE, "name": "Pails", "choices": [{"item": "x"}]}, "only a Choice column"),
    ):  # fmt: skip
        with pytest.raises(ColumnRefused, match=says):
            customcolumns.clean_columns([*columns, wrong])


def test_t13a_choices_import_from_csv() -> None:
    data = b"\xef\xbb\xbfItem,Package,Number\r\n"
    data += b'"SAMPLE primer, grey",,"1,350"\r\n\r\nSAMPLE enamel,pipe-\r\n'
    got = customcolumns.choices_from_csv(data)
    assert got == [{"item": "SAMPLE primer, grey", "number": "1350"},
                   {"item": "SAMPLE enamel", "package": "PIPE"}]  # fmt: skip
    assert customcolumns.choices_from_csv(customcolumns.choices_as_csv(got).encode()) == got
    for bad, says in (
        (b"", "no items"), (b"Item\n", "no items"), (b"\xff\xfe", "not a CSV"),
        (b"a,b,c,d", "row 1 has more than"), (b"a\nb,,ten", "row 2: b: ten is not a number"),
        (b"a\n,X", "row 2: a choice needs its item"), (b"a,TOO-LONG", "row 1"),
        (b"x" * 1_000_001, "larger than 1 MB"),
    ):  # fmt: skip
        with pytest.raises(ColumnRefused, match=says):
            customcolumns.choices_from_csv(bad)
    twice = {"name": "Paint", "kind": "Choice", "choices": [{"item": "a"}, {"item": "A"}]}
    with pytest.raises(ColumnRefused, match="listed twice"):
        customcolumns.clean_column(twice)


@pytest.mark.django_db
def test_t13a_the_page_saves_versions(team: Team) -> None:
    admin = _client(team.admin, team.admin_secret)
    assert _client(team.estimator, team.estimator_secret).get(PAGE).status_code == 403

    def send(base: int, status: int = 302, **form: Any) -> str:
        got = admin.post(PAGE, {"base": base, "reason": "SAMPLE reason", **form})
        assert got.status_code == status, got.content
        return str(got.content.decode())

    send(0, action="add", **COVERAGE)
    send(1, action="add", **GALLONS, choices="left, over, 1")  # another kind's box is not used
    file = SimpleUploadedFile("SAMPLE.csv", b"SAMPLE enamel,PIPE\n", content_type="text/csv")
    send(2, action="add", name="Paint", kind="Choice", choices="SAMPLE primer,,350", file=file)
    now = customcolumns.latest()
    assert now is not None and (now.version, now.columns) == (3, [COVERAGE, GALLONS, PAINT])
    # renaming a column renames it in the formulas; removing one in use is refused
    send(3, action="change", at=0, name="Spread", kind="Number")
    now = customcolumns.latest()
    assert now is not None and now.columns[1]["formula"] == "Quantity / Spread"
    assert "its formula uses spread" in send(4, 400, action="remove", at=0)
    assert "changed by someone else" in send(3, 409, action="remove", at=1)
    assert "enter a reason" in send(4, 400, action="remove", at=1, reason=" ")
    kept = send(4, 400, action="add", name="Unit rate", kind="Text")
    assert "contains rate" in kept and 'value="Unit rate"' in kept
    send(4, action="down", at=0)
    shown = admin.get(f"{PAGE}?edit=2").content.decode()
    assert "SAMPLE enamel,PIPE," in shown and "Version 5" in shown
    log = ChangeLog.objects.filter(record_type__iexact="takeoff.takeoffcolumnsversion").latest("pk")
    assert (log.person, log.reason) == (str(team.admin.pk), "SAMPLE reason")
    first = TakeoffColumnsVersion.objects.get(version=1)
    with pytest.raises(ToolSetChangeRefused):
        first.save()
    with pytest.raises(SettingRefused, match="only an Administrator"):
        customcolumns.save_columns(team.estimator, [], reason="SAMPLE", base=5)


@pytest.mark.django_db
def test_t13a_a_bid_keeps_its_copy_when_the_company_changes(team: Team) -> None:
    first = customcolumns.save_columns(team.admin, [COVERAGE, GALLONS], reason="SAMPLE", base=0)
    bid = _bid(team, "SAMPLE-T13A-1")
    _answer_all(bid, team)
    costcodes.choose_masterformat(team.admin, "SAMPLE choice")
    assert customcolumns.of_bid(bid) == []
    intake.complete(bid, by=team.manager)
    copy = BidTakeoffColumns.objects.get(bid=bid)
    assert (copy.columns, copy.company_version) == ([COVERAGE, GALLONS], first)
    customcolumns.save_columns(team.admin, [PAINT], reason="SAMPLE", base=1)
    assert customcolumns.of_bid(bid) == [COVERAGE, GALLONS]


@pytest.mark.django_db
def test_t13c_a_bid_started_earlier_gets_them_from_a_button(team: Team) -> None:
    bid = _bid(team, "SAMPLE-T13C-1")
    page = f"/bids/{bid.bid_id}/takeoff/columns/"
    client = _client(team.estimator, team.estimator_secret)
    customcolumns.save_columns(team.admin, [COVERAGE], reason="SAMPLE", base=0)
    assert "Add them to this bid" not in client.get(page).content.decode()  # intake not done yet
    assert client.post(page, {"action": "get"}).status_code == 400
    _answer_all(bid, team)
    costcodes.choose_masterformat(team.admin, "SAMPLE choice")
    intake.complete(bid, by=team.manager)
    assert customcolumns.of_bid(bid) == [COVERAGE]
    # later the company changes one column, adds two and makes a tool set
    text = {"name": "Coverage", "kind": "Text"}
    customcolumns.save_columns(team.admin, [text, PAINT], reason="SAMPLE", base=1)
    toolsets.save_set(team.admin, "SAMPLE set", [], reason="SAMPLE")
    shown = client.get(page).content.decode()
    assert "columns <strong>Paint</strong>" in shown and "SAMPLE set" in shown
    assert 'id="lacks"' not in shown  # that is the Takeoff page's own line
    assert _client(team.admin, team.admin_secret).post(page, {"action": "get"}).status_code == 403
    assert client.post(page, {"action": "get"}).status_code == 302
    assert customcolumns.of_bid(bid) == [COVERAGE, PAINT]  # its own column is unchanged
    assert BidToolSet.objects.get(bid=bid).name == "SAMPLE set"
    assert "Add them to this bid" not in client.get(page).content.decode()
    # a formula that cannot work with the bid's own column is refused in words, nothing added
    number = {"name": "Coats", "kind": "Formula", "formula": "Quantity * Paint size"}
    size = {"name": "Paint size", "kind": "Number"}
    BidTakeoffColumns.objects.filter(bid=bid).update(
        columns=[{"name": "Paint size", "kind": "Text"}]
    )
    customcolumns.save_columns(team.admin, [size, number], reason="SAMPLE", base=2)
    refused = client.post(page, {"action": "get"})
    assert refused.status_code == 400 and "its formula uses paint size" in refused.content.decode()
    assert len(customcolumns.of_bid(bid)) == 1
