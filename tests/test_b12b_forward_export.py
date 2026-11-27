"""B12b: log forwarding and audit export (design 11.1 Audit, "logging to the SIEM").

Done when: test_every_log_row_forwarded_as_one_json_line (stdout and a syslog collector,
UDP and TCP) and test_administrator_exports_each_log_by_date_range (CSV by date range,
each export logged as a download). All accounts, collectors and values are SAMPLE.
"""

import csv
import io
import json
import logging
import logging.config
import socket
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import StreamingHttpResponse
from django.test import Client
from test_b11a_signin import _account, _full_sign_in

from app.config.logforward import ForwardTarget, JsonSyslogHandler, audit_logging, load_forward
from app.core.audit import audit_context, record_download, record_event
from app.core.contracts import Role
from app.core.export import safe_cell
from app.core.models import AuditEvent, AuditKind, ChangeLog, DownloadLog, Outcome, User

pytestmark = pytest.mark.django_db
EXPORT_URL = "/administration/audit/export/"
PREFIX = b"<14>bidsuite: "  # facility user (1) * 8 + info (6)


# --- SAMPLE syslog collectors on 127.0.0.1 -------------------------------------


class Collector:
    def __init__(self, protocol: str) -> None:
        self.protocol = protocol
        kind = socket.SOCK_STREAM if protocol == "tcp" else socket.SOCK_DGRAM
        self.sock = socket.socket(socket.AF_INET, kind)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.messages: list[bytes] = []
        if protocol == "tcp":
            self.sock.listen(1)
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        if self.protocol == "udp":
            while True:
                data, _ = self.sock.recvfrom(65535)
                self.messages.append(data)
        conn, _ = self.sock.accept()
        buffer = b""
        while chunk := conn.recv(65535):
            buffer += chunk
            *lines, buffer = buffer.split(b"\n")
            self.messages.extend(lines)

    def lines(self, count: int) -> list[dict[str, Any]]:
        deadline = time.monotonic() + 5
        while len(self.messages) < count and time.monotonic() < deadline:
            time.sleep(0.02)
        out = []
        for message in self.messages:
            assert message.startswith(PREFIX), message
            out.append(json.loads(message[len(PREFIX) :].rstrip(b"\x00").decode()))
        return out


@pytest.fixture
def forwarding() -> Iterator[Callable[[str], Collector]]:
    """Configure logging as prod does with BIDSUITE_LOG_FORWARD; restore the test settings after."""

    def start(protocol: str) -> Collector:
        collector = Collector(protocol)
        scheme = "syslog+tcp" if protocol == "tcp" else "syslog"
        target = load_forward({"BIDSUITE_LOG_FORWARD": f"{scheme}://127.0.0.1:{collector.port}"})
        logging.config.dictConfig(audit_logging(target))
        return collector

    yield start
    for handler in logging.getLogger("bidsuite.audit").handlers:
        handler.close()
    logging.config.dictConfig(settings.LOGGING)


def _write_sample_rows() -> None:
    with audit_context(person="", source="system", reason="SAMPLE B12b"):
        user = User.objects.create_user(username="sample-b12b-row", role=Role.USER.value)
        user.first_name = "Sample"
        user.save()
        record_event(AuditKind.ACCOUNT_CHANGE, "SAMPLE event", person=user.pk)
        record_download(user.pk, "SAMPLE/file.pdf", allowed=False, bid_id="SAMPLE-1")


def _db_rows() -> set[tuple[str, int]]:
    return (
        {("change", pk) for pk in ChangeLog.objects.values_list("pk", flat=True)}
        | {("audit", pk) for pk in AuditEvent.objects.values_list("pk", flat=True)}
        | {("download", pk) for pk in DownloadLog.objects.values_list("pk", flat=True)}
    )


# --- Done when: forwarding -------------------------------------------------------


@pytest.mark.parametrize("protocol", ["udp", "tcp"])
def test_every_log_row_forwarded_as_one_json_line(
    protocol: str,
    forwarding: Callable[[str], Collector],
    capsys: pytest.CaptureFixture[str],
    django_capture_on_commit_callbacks: Any,
) -> None:
    collector = forwarding(protocol)
    with django_capture_on_commit_callbacks(execute=True):
        _write_sample_rows()
    rows = _db_rows()
    assert {log for log, _ in rows} == {"change", "audit", "download"}

    stdout = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(stdout) == len(rows)
    assert {(line["log"], line["id"]) for line in stdout} == rows
    forwarded = collector.lines(len(rows))
    assert forwarded == stdout  # same lines, same order, one message per row


def test_stdout_is_default_and_no_line_goes_elsewhere(
    capsys: pytest.CaptureFixture[str], django_capture_on_commit_callbacks: Any
) -> None:
    assert load_forward({}) is None and load_forward({"BIDSUITE_LOG_FORWARD": " "}) is None
    assert [h["()"].__name__ for h in audit_logging(None)["handlers"].values() if "()" in h] == [
        "StdoutLineHandler"
    ]
    with django_capture_on_commit_callbacks(execute=True):
        record_download("", "SAMPLE/other.pdf", allowed=True)
    captured = capsys.readouterr()
    assert json.loads(captured.out)["file_ref"] == "SAMPLE/other.pdf"
    assert "SAMPLE/other.pdf" not in captured.err


@pytest.mark.parametrize(
    ("value", "target"),
    [
        (
            "syslog://collector.sample.invalid:514",
            ForwardTarget("collector.sample.invalid", 514, "udp"),
        ),
        ("syslog+tcp://192.0.2.10:6514", ForwardTarget("192.0.2.10", 6514, "tcp")),
        ("syslog://[2001:db8::1]:514", ForwardTarget("2001:db8::1", 514, "udp")),
    ],
)
def test_forward_value_accepted(value: str, target: ForwardTarget) -> None:
    assert load_forward({"BIDSUITE_LOG_FORWARD": value}) == target


@pytest.mark.parametrize(
    "value",
    [
        "collector.sample.invalid:514",
        "syslog://collector.sample.invalid",
        "syslog://:514",
        "syslog://collector.sample.invalid:0",
        "syslog://collector.sample.invalid:99999",
        "syslog+tls://collector.sample.invalid:6514",
        "syslog://collector.sample.invalid:514/path",
        "syslog://user@collector.sample.invalid:514",
        "https://collector.sample.invalid:514",
    ],
)
def test_malformed_forward_value_refuses_to_start(value: str) -> None:
    with pytest.raises(ImproperlyConfigured, match="BIDSUITE_LOG_FORWARD"):
        load_forward({"BIDSUITE_LOG_FORWARD": value})


def test_unreachable_collector_does_not_stop_logging(capsys: pytest.CaptureFixture[str]) -> None:
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    port = closed.getsockname()[1]
    closed.close()  # nothing listens on this SAMPLE port
    handler = JsonSyslogHandler("127.0.0.1", port, "tcp")  # no error at start
    record = logging.LogRecord(
        "bidsuite.audit", logging.INFO, __file__, 1, '{"log": "x"}', None, None
    )
    handler.handle(record)
    handler.handle(record)
    handler.close()
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 2 and all("log forwarding to 127.0.0.1" in line for line in err)


# --- Done when: export -------------------------------------------------------------


def _admin_client() -> tuple[Client, User]:
    admin, secret = _account("b12b-admin", role=Role.ADMINISTRATOR)
    client = Client()
    assert _full_sign_in(client, admin, secret)
    return client, admin


def _csv(response: Any) -> list[dict[str, str]]:
    assert isinstance(response, StreamingHttpResponse)
    text = b"".join(response.streaming_content).decode()  # type: ignore[arg-type]
    return list(csv.DictReader(io.StringIO(text)))


def _at(day: int, hour: int = 0, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 1, day, hour, minute, second, tzinfo=UTC)


EDGES = [_at(1, 23, 59, 59), _at(2), _at(3, 23, 59, 59), _at(4)]  # only the middle two are in range


def _dated_rows(log: str) -> None:
    for n, when in enumerate(EDGES):
        if log == "change":
            ChangeLog.objects.create(
                timestamp=when,
                record=f"SAMPLE {n}",
                field="name",
                old="a",
                new=f"b{n}",
                source="system",
                record_type="core.Sample",
                record_id=str(n),
            )
        elif log == "audit":
            AuditEvent.objects.create(
                at=when, kind=AuditKind.SIGN_IN, person=str(n), detail={"n": n}
            )
        else:
            DownloadLog.objects.create(at=when, file_ref=f"SAMPLE/{n}.pdf", outcome=Outcome.ALLOWED)


@pytest.mark.parametrize(
    ("log", "time_column", "columns"),
    [
        (
            "change",
            "timestamp",
            [
                "change_id",
                "timestamp",
                "person",
                "record",
                "field",
                "old",
                "new",
                "reason",
                "source",
                "bid_id",
                "record_type",
                "record_id",
            ],
        ),
        ("audit", "at", ["event_id", "at", "kind", "person", "outcome", "detail"]),
        (
            "download",
            "at",
            ["download_id", "at", "person", "bid_id", "file_ref", "outcome", "detail"],
        ),
    ],
)
def test_administrator_exports_each_log_by_date_range(
    log: str, time_column: str, columns: list[str]
) -> None:
    client, admin = _admin_client()
    _dated_rows(log)
    before = DownloadLog.objects.count()

    response = client.get(EXPORT_URL, {"log": log, "from": "2026-01-02", "to": "2026-01-03"})
    assert response.status_code == 200
    assert response["Content-Type"] == "text/csv; charset=utf-8"
    assert response["Content-Disposition"] == (
        f'attachment; filename="bidsuite-{log}-log-2026-01-02-to-2026-01-03.csv"'
    )
    rows = _csv(response)
    assert set(columns) <= set(rows[0]) and len(rows[0]) == len(columns)
    assert [datetime.fromisoformat(r[time_column]) for r in rows] == EDGES[1:3]

    logged = DownloadLog.objects.order_by("pk")[before:]
    assert len(logged) == 1
    entry = logged[0]
    assert (entry.person, entry.outcome) == (str(admin.pk), Outcome.ALLOWED)
    assert entry.file_ref == f"audit-export:{log}:2026-01-02..2026-01-03"
    assert entry.detail == {"log": log, "from": "2026-01-02", "to": "2026-01-03", "rows": 2}


def test_export_never_contains_its_own_download_row() -> None:
    client, _ = _admin_client()
    today = datetime.now(UTC).date().isoformat()
    rows = _csv(client.get(EXPORT_URL, {"log": "download", "from": today, "to": today}))
    own = DownloadLog.objects.latest("pk")
    assert own.file_ref.startswith("audit-export:download:")
    assert str(own.pk) not in {r["download_id"] for r in rows}
    assert own.detail["rows"] == len(rows)


def test_formula_cells_are_quoted() -> None:
    assert [
        safe_cell(v) for v in ("=1+1", "+1", "-2", "@x", "\tx", "\rx", "ok", None, {"a": 1})
    ] == [
        "'=1+1",
        "'+1",
        "'-2",
        "'@x",
        "'\tx",
        "'\rx",
        "ok",
        "",
        '{"a": 1}',
    ]
    client, _ = _admin_client()
    ChangeLog.objects.create(
        timestamp=_at(2),
        record="SAMPLE",
        field="name",
        old=None,
        new='=HYPERLINK("x")',
        source="system",
        record_type="core.Sample",
        record_id="1",
    )
    rows = _csv(client.get(EXPORT_URL, {"log": "change", "from": "2026-01-02", "to": "2026-01-02"}))
    assert rows[0]["new"] == '\'=HYPERLINK("x")' and rows[0]["old"] == ""


def _refusals() -> list[DownloadLog]:
    return list(DownloadLog.objects.filter(outcome=Outcome.REFUSED).order_by("pk"))


def test_export_refused_for_signed_out_and_users_and_logged() -> None:
    params = {"log": "audit", "from": "2026-01-01", "to": "2026-01-31"}
    response = Client().get(EXPORT_URL, params)
    assert response.status_code == 302 and "/accounts/login/" in response["Location"]

    user, secret = _account("b12b-user")
    client = Client()
    assert _full_sign_in(client, user, secret)
    assert client.get(EXPORT_URL, params).status_code == 403

    refused = _refusals()
    assert [(r.person, r.detail["reason"]) for r in refused] == [
        ("", "signed out"),
        (str(user.pk), "not an Administrator"),
    ]
    assert all(r.file_ref == "audit-export:audit:2026-01-01..2026-01-31" for r in refused)


@pytest.mark.parametrize(
    "params",
    [
        {"log": "approvals", "from": "2026-01-01", "to": "2026-01-02"},
        {"log": "audit", "from": "2026-01-02"},
        {"log": "audit", "from": "2026-13-01", "to": "2026-01-02"},
        {"log": "audit", "from": "2026-01-03", "to": "2026-01-02"},
    ],
)
def test_export_bad_parameters_refused_and_logged(params: dict[str, str]) -> None:
    client, admin = _admin_client()
    assert client.get(EXPORT_URL, params).status_code == 400
    assert [(r.person, r.detail["reason"]) for r in _refusals()] == [
        (str(admin.pk), "bad parameters")
    ]


def test_export_is_get_only_and_linked_from_administration() -> None:
    client, _ = _admin_client()
    assert client.post(EXPORT_URL, {"log": "audit"}).status_code == 405
    page = client.get("/administration/").content.decode()
    assert f'action="{EXPORT_URL}"' in page and 'name="from"' in page and 'name="to"' in page
