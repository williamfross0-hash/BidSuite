"""B46c2: the ERP export (design 4B ERP row, 9.9, 9.8a, 5.1).

Done when ("Export matches the chosen format (generic CSV, and an uploaded SAMPLE template);
package and line IDs are on every line; the export is logged"):
- test_b46c2_generic_csv_has_package_and_line_ids_and_is_logged,
- test_b46c2_template_upload_is_administrator_only_and_versions_kept,
- test_b46c2_export_through_uploaded_csv_template,
- test_b46c2_export_through_uploaded_xlsx_template_keeps_layout,
- test_b46c2_export_is_permission_checked.
SAMPLE data only.
"""

import csv
import hashlib
import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b13a_upload import EICAR, FakeClamd, clamd  # noqa: F401
from test_b18a_steps import Team
from test_b20a_estimate import team  # noqa: F401
from test_b43_vendors_quotes import _item
from test_b44b_flowdowns import _in_package
from test_b45b_costrules import _quote
from test_b45c1_export import _filled

from app.core.installsettings import save_erp
from app.core.models import AuditEvent, DownloadLog, ErpFormat, User
from app.estimating.models import Bid, BidCategory, BidDeleteRefused
from app.purchasing.erp import COLUMNS, NO_QUOTE, ErpExportRefused, erp_lines, export_erp
from app.purchasing.erptemplate import (
    FOLDER,
    UPLOAD_ACTION,
    TemplateRefused,
    current_template,
    history,
    upload_template,
)
from app.purchasing.quoteprices import quote_cost
from app.purchasing.selection import select_quote
from app.rules.categories import InformationCategory

pytestmark = pytest.mark.django_db
TEMPLATE_CSV = b"SAMPLE Vendor Ref,Item ID,Package ID,Extension,SAMPLE GL Account\r\n"


@pytest.fixture
def files(settings: SettingsWrapper, tmp_path: Path, clamd: FakeClamd) -> Iterator[Path]:  # noqa: F811
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    settings.BIDSUITE_SCAN_ADDRESS = f"127.0.0.1:{clamd.port}"
    yield tmp_path


def _bid(people: Team, no: str, cui: bool = False) -> tuple[Bid, User, str, str]:
    """B45c1 _filled: item 1 in PO-SAMPLE-1 with priced QTE-0001 selected; item 2 in the
    package with an unpriced quote selected; item 3 in no package."""
    bid, item, by = _filled(people, no)
    _in_package(bid, item, "PO-SAMPLE-1")
    select_quote(bid.bid_id, item, "QTE-0001", by=by)
    second = _item(bid, by, "SAMPLE strainer")
    _in_package(bid, second, "PO-SAMPLE-1")
    select_quote(bid.bid_id, second, _quote(bid, second, by, name="SAMPLE Supply Three"), by=by)
    _item(bid, by, "SAMPLE unpackaged gasket")
    if cui:
        BidCategory.objects.create(bid=bid, category=InformationCategory.CUI.value,
                                   created_by=people.manager)  # fmt: skip
    return bid, User.objects.get(pk=int(by)), item, second


def _rows(data: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(data.decode("utf-8"))))


def _logged(bid: Bid) -> list[DownloadLog]:
    return list(DownloadLog.objects.filter(file_ref=f"erp-export:{bid.bid_id}").order_by("pk"))


def _accounting(people: Team) -> None:
    save_erp(people.admin, ErpFormat.ACCOUNTING.value, "SAMPLE: use our ERP template")


def test_b46c2_generic_csv_has_package_and_line_ids_and_is_logged(team: Team) -> None:  # noqa: F811
    bid, user, item, second = _bid(team, "SAMPLE-B46C2-1", cui=True)
    out = export_erp(user, bid.bid_id)  # the install default is Generic CSV (4B)
    assert out.erp_format == ErpFormat.GENERIC_CSV and out.content_type == "text/csv"
    rows = _rows(out.data)
    assert rows[0] == ["CUI"] and rows[-1] == ["CUI"]  # the banner first and last
    assert tuple(rows[1]) == COLUMNS
    lines = {r[4]: dict(zip(COLUMNS, r, strict=True)) for r in rows[2:-1]}
    assert set(lines) == {item, second}  # the unpackaged item is not exported
    for line in lines.values():  # package and line IDs on every line (9.9)
        assert line["Package ID"] == "PO-SAMPLE-1" and line["Item ID"]
    cost = quote_cost(bid.bid_id, "QTE-0001")
    priced = lines[item]
    assert priced["Selected Quote ID"] == "QTE-0001" and priced["Supplier"] == "SAMPLE Supply One"
    assert priced["Extension"] == f"{cost.extension.to_cents().value:f}"  # cents at the line
    assert priced["Complete delivered cost"] == f"{cost.delivered.to_cents().value:f}"
    unpriced = lines[second]  # Unknown stays Unknown, never 0 (5.1)
    assert unpriced["Unit price"] == "Unknown" and unpriced["Extension"] == "Unknown"
    assert unpriced["Complete delivered cost"].startswith("Unknown – Known subtotal")
    assert out.file_name.startswith("CUI_ERP_") and out.file_name.endswith(".csv")
    (log,) = _logged(bid)
    assert log.outcome == "Allowed" and log.person == str(user.pk)
    assert log.detail["sha256"] == hashlib.sha256(out.data).hexdigest() == out.sha256
    assert log.detail["format"] == "Generic CSV" and log.detail["lines"] == 2
    assert log.detail["marking"] == "CUI" and log.detail["name"] == out.file_name


def test_b46c2_no_selected_quote_reads_unknown(team: Team) -> None:  # noqa: F811
    bid, item, _ = _filled(team, "SAMPLE-B46C2-2")
    _in_package(bid, item, "PO-SAMPLE-1")
    (line,) = erp_lines(bid.bid_id)
    assert line[0] == "PO-SAMPLE-1" and line[4] == item and line[10] == NO_QUOTE


def test_b46c2_template_upload_is_administrator_only_and_versions_kept(
    team: Team,  # noqa: F811
    files: Path,
) -> None:
    for user, name, data, reason, why in (
        (team.estimator, "t.csv", TEMPLATE_CSV, "SAMPLE", "only an Administrator"),
        (team.admin, "t.csv", TEMPLATE_CSV, " ", "give a reason"),
        (team.admin, "t.txt", TEMPLATE_CSV, "SAMPLE", "upload a .csv or .xlsx"),
        (team.admin, "t.csv", b"SAMPLE Ref,Package ID\r\n", "SAMPLE", "must name Item ID"),
        (team.admin, "t.csv", b"Item ID,Package ID\r\n" + EICAR, "SAMPLE", "malware found"),
    ):
        with pytest.raises(TemplateRefused, match=why):
            upload_template(user, name, data, reason)
    refused = AuditEvent.objects.filter(kind="Administrator action", outcome="Refused")
    assert refused.count() == 5  # every refusal is logged
    assert current_template() is None
    first = upload_template(team.admin, "SAMPLE_ERP_v1.csv", TEMPLATE_CSV, "SAMPLE first")
    second = upload_template(team.admin, "SAMPLE_ERP_v2.csv", b"Item ID,Package ID\r\n",
                             "SAMPLE: fewer columns")  # fmt: skip
    assert [t.version for t in history()] == [2, 1]  # earlier versions kept
    assert current_template() == second and first.headers[1:3] == ["Item ID", "Package ID"]
    for row, data in ((first, TEMPLATE_CSV), (second, b"Item ID,Package ID\r\n")):
        assert (files / FOLDER / row.sha256).read_bytes() == data  # stored unchanged
    with pytest.raises(BidDeleteRefused):
        first.delete()  # never deleted
    kept = AuditEvent.objects.filter(kind="Administrator action", outcome="Allowed")
    assert [e.detail["version"] for e in kept if e.detail.get("action") == UPLOAD_ACTION] == [1, 2]


def test_b46c2_export_through_uploaded_csv_template(team: Team, files: Path) -> None:  # noqa: F811
    bid, user, item, second = _bid(team, "SAMPLE-B46C2-3", cui=True)
    _accounting(team)
    with pytest.raises(ErpExportRefused, match="no accounting-system import template"):
        export_erp(user, bid.bid_id)
    upload_template(team.admin, "SAMPLE_ERP.csv", TEMPLATE_CSV, "SAMPLE template")
    out = export_erp(user, bid.bid_id)
    rows = _rows(out.data)
    assert rows[0] == TEMPLATE_CSV.decode().strip().split(",")  # the template's layout kept
    lines = {r[1]: r for r in rows[1:]}
    assert set(lines) == {item, second} and len(rows) == 3  # no banner lines inside
    cost = quote_cost(bid.bid_id, "QTE-0001")
    assert lines[item] == ["", item, "PO-SAMPLE-1", f"{cost.extension.to_cents().value:f}", ""]
    assert lines[second][2] == "PO-SAMPLE-1" and lines[second][3] == "Unknown"
    assert out.file_name.startswith("CUI_ERP_")  # the marking is in the file name and log
    allowed = [log for log in _logged(bid) if log.outcome == "Allowed"]
    (log,) = allowed
    assert log.detail["format"] == "Generic accounting export"
    assert log.detail["template_version"] == 1 and log.detail["marking"] == "CUI"
    assert log.detail["sha256"] == hashlib.sha256(out.data).hexdigest()


def test_b46c2_export_through_uploaded_xlsx_template_keeps_layout(
    team: Team,  # noqa: F811
    files: Path,
) -> None:
    bid, user, item, second = _bid(team, "SAMPLE-B46C2-4", cui=True)
    _accounting(team)
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "SAMPLE Import"
    sheet.append(["Package ID", "SAMPLE Memo", "Item ID", "Supplier"])
    sheet.append(["SAMPLE-ROW", "delete me", "SAMPLE-ITEM", "SAMPLE"])  # a sample data row
    buffer = io.BytesIO()
    book.save(buffer)
    upload_template(team.admin, "SAMPLE_ERP.xlsx", buffer.getvalue(), "SAMPLE xlsx template")
    out = export_erp(user, bid.bid_id)
    assert out.file_name.endswith(".xlsx")
    ws = load_workbook(io.BytesIO(out.data)).worksheets[0]
    assert ws.title == "SAMPLE Import"
    values = [list(r) for r in ws.iter_rows(values_only=True)]
    assert values[0] == ["Package ID", "SAMPLE Memo", "Item ID", "Supplier"]
    assert sorted(str(v[2]) for v in values[1:]) == sorted([item, second])  # sample row gone
    assert all(v[0] == "PO-SAMPLE-1" and v[1] is None for v in values[1:])
    assert ws.oddHeader is not None and ws.oddFooter is not None
    assert ws.oddHeader.center.text == "CUI" and ws.oddFooter.center.text == "CUI"


def test_b46c2_export_is_permission_checked(team: Team) -> None:  # noqa: F811
    bid, _, _, _ = _bid(team, "SAMPLE-B46C2-5")
    for user, status in ((team.outsider, 403), (team.admin, 403)):
        with pytest.raises(ErpExportRefused) as refused:
            export_erp(user, bid.bid_id)
        assert refused.value.status == status
    logs = _logged(bid)
    assert [log.outcome for log in logs] == ["Refused", "Refused"]
    assert all(log.detail["reason"] == "not on the bid team" for log in logs)
