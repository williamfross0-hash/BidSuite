"""Audit log forwarding (B12b; design 11.1 "logging to the SIEM", "the enclave's log collector").

Every audit, change and download row is one JSON line on the bidsuite.audit logger (B12a).
Those lines always go to stdout (for the Docker log driver). With the install value
BIDSUITE_LOG_FORWARD they also go to a syslog collector through the standard library:

    syslog://host:port      UDP
    syslog+tcp://host:port  TCP (each message ends with a newline)

Messages use the standard library's RFC 3164 form: "<14>bidsuite: {json}" (facility user,
level info). Syslog is best effort (B12 plan, design owner 2026-11-27): an unreachable
collector does not stop the server, a failed send writes one warning line to stderr, and
nothing is queued or sent again. stdout is the path that carries every line.
TODO(design): 11.1 "logging to the SIEM": who receives the logs, TLS, and resending missed
lines are not designed (resending would need the background-jobs block).
"""

import logging
import socket
import sys
import traceback
from collections.abc import Mapping
from dataclasses import dataclass
from logging.handlers import SysLogHandler
from typing import Any
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

SCHEMES = {"syslog": "udp", "syslog+tcp": "tcp"}


@dataclass(frozen=True)
class ForwardTarget:
    host: str
    port: int
    protocol: str  # "udp" | "tcp"


def load_forward(env: Mapping[str, str]) -> ForwardTarget | None:
    """Read BIDSUITE_LOG_FORWARD. Unset or empty: None (stdout only). A malformed value
    raises ImproperlyConfigured, so the server refuses to start."""
    raw = env.get("BIDSUITE_LOG_FORWARD", "").strip()
    if not raw:
        return None
    problem = ImproperlyConfigured(
        "BIDSUITE_LOG_FORWARD must be syslog://host:port (UDP) or syslog+tcp://host:port (TCP)"
    )
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise problem from exc
    extra = parts.path or parts.query or parts.fragment or parts.username or parts.password
    if parts.scheme not in SCHEMES or not parts.hostname or port is None or port < 1 or extra:
        raise problem
    return ForwardTarget(host=parts.hostname, port=port, protocol=SCHEMES[parts.scheme])


class StdoutLineHandler(logging.StreamHandler):  # type: ignore[type-arg]
    """Writes each record to the current sys.stdout (looked up at every write)."""

    def __init__(self) -> None:
        super().__init__(sys.stdout)

    def emit(self, record: logging.LogRecord) -> None:
        self.stream = sys.stdout
        super().emit(record)


class JsonSyslogHandler(SysLogHandler):
    """Standard-library syslog handler: tag "bidsuite", newline framing over TCP,
    no error at start when the collector is not listening yet, one stderr line per failure."""

    def __init__(self, host: str, port: int, protocol: str) -> None:
        self.tcp = protocol == "tcp"
        self.target = f"{host}:{port}"
        socktype = socket.SOCK_STREAM if self.tcp else socket.SOCK_DGRAM
        try:
            super().__init__(address=(host, port), socktype=socktype, timeout=5)
        except OSError:
            self.socket = None  # connected again at the next line (SysLogHandler.emit)
        self.ident = "bidsuite: "
        self.append_nul = not self.tcp

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        return line + "\n" if self.tcp else line

    def handleError(self, record: logging.LogRecord) -> None:  # noqa: N802 (logging API)
        error = sys.exc_info()[1]
        sys.stderr.write(
            f"bidsuite: log forwarding to {self.target} failed, line not forwarded: {error!r}\n"
        )
        if self.socket is not None:
            self.socket.close()
            self.socket = None  # reconnect for the next line


class ServerErrorFormatter(logging.Formatter):
    """BS-057: a server error as path, exception type and code locations. The exception's
    message and local values are left out: they can hold bid data (CLAUDE.md 5)."""

    def format(self, record: logging.LogRecord) -> str:
        lines = [record.getMessage()]
        if record.exc_info and record.exc_info[1] is not None:
            error: BaseException | None = record.exc_info[1]
            while error is not None:
                lines.append(type(error).__name__)
                lines += [
                    f'  File "{f.filename}", line {f.lineno}, in {f.name}'
                    for f in traceback.extract_tb(error.__traceback__)
                ]
                error = error.__cause__ or error.__context__
        return "\n".join(lines)


def audit_logging(target: ForwardTarget | None) -> dict[str, Any]:
    """The Django LOGGING setting: bidsuite.security human lines on the console (stderr);
    bidsuite.audit JSON lines on stdout and, when target is set, to the syslog collector."""
    handlers: dict[str, Any] = {
        "console": {"class": "logging.StreamHandler"},
        "audit_stdout": {"()": StdoutLineHandler, "formatter": "line"},
        "server_errors": {"class": "logging.StreamHandler", "formatter": "server_error"},
    }
    audit = ["audit_stdout"]
    if target is not None:
        handlers["audit_syslog"] = {
            "()": JsonSyslogHandler,
            "host": target.host,
            "port": target.port,
            "protocol": target.protocol,
            "formatter": "line",
        }
        audit.append("audit_syslog")
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "line": {"format": "%(message)s"},
            "server_error": {"()": ServerErrorFormatter},
        },
        "handlers": handlers,
        "loggers": {
            "django.request": {
                "handlers": ["server_errors"],
                "level": "ERROR",
                "propagate": False,
            },
            "bidsuite.security": {"handlers": ["console"], "level": "INFO"},
            "bidsuite.audit": {"handlers": audit, "level": "INFO", "propagate": False},
        },
    }
