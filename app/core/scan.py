"""Malware scan of uploads through the scan container's clamd (design 4C, 4.1 "ClamAV in
the scan container (clamd INSTREAM)", 4.4).

Protocol: the clamd INSTREAM command. Send b"zINSTREAM\\0", then chunks each prefixed by
its length as 4 bytes big-endian, then 4 zero bytes; clamd answers one NUL-terminated
line: "stream: OK", "stream: <signature> FOUND" or "... ERROR".

Fail closed (B13a plan Q2): a scanner that cannot be reached, times out or answers
anything but OK or FOUND raises ScanUnavailable, and the upload is refused.
TODO(design): 4.4 does not give the clamd address; BIDSUITE_SCAN_ADDRESS defaults to
"scan:3310" (clamd's usual port, Not verified for the clamav/clamav:stable image).
TODO(design): 4C sets no upload size limit; clamd's own StreamMaxLength applies. B98: the
shipped clamav/clamav:stable image (ClamAV 1.5.5, tried 2026-12-17) answered "INSTREAM size
limit exceeded" above about 100 MB; that answer raises ScanTooLarge so the person is told
to split the file, not that the scanner is down (an early close with no answer stays
ScanUnavailable).
"""

import socket
import struct
from collections.abc import Iterable
from dataclasses import dataclass

from django.conf import settings

CHUNK = 64 * 1024
DEFAULT_TIMEOUT_SECONDS = 120.0  # build choice: a large drawing set takes time to scan


class ScanUnavailable(Exception):
    """The scanner could not give a verdict; the upload is refused (fail closed)."""


class ScanTooLarge(ScanUnavailable):
    """clamd refused the stream as larger than its StreamMaxLength (still fail closed)."""

    def __init__(self) -> None:
        super().__init__(TOO_LARGE)


TOO_LARGE = (
    "the file is larger than the malware scanner accepts; split it (for example a drawing "
    "set into parts) and upload the parts"
)


@dataclass(frozen=True)
class ScanResult:
    clean: bool
    signature: str  # "" when clean


def scan_address() -> tuple[str, int]:
    """BIDSUITE_SCAN_ADDRESS as (host, port); default scan:3310."""
    value = str(getattr(settings, "BIDSUITE_SCAN_ADDRESS", "scan:3310"))
    host, sep, port = value.rpartition(":")
    if not sep or not host or not port.isdigit() or not 0 < int(port) < 65536:
        raise ScanUnavailable(f"BIDSUITE_SCAN_ADDRESS is not host:port: {value!r}")
    return host, int(port)


def scan_stream(chunks: Iterable[bytes]) -> ScanResult:
    """Send the chunks to clamd INSTREAM and return its verdict."""
    host, port = scan_address()
    timeout = float(getattr(settings, "BIDSUITE_SCAN_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.sendall(b"zINSTREAM\0")
            try:
                for chunk in chunks:
                    for start in range(0, len(chunk), CHUNK):
                        part = chunk[start : start + CHUNK]
                        sock.sendall(struct.pack(">I", len(part)) + part)
                sock.sendall(struct.pack(">I", 0))
            except BrokenPipeError, ConnectionResetError:
                pass  # clamd stopped reading (size limit); its answer, if any, says why
            answer = _answer(sock)
    except OSError as error:
        raise ScanUnavailable(f"scanner not reachable: {error}") from error
    return parse_answer(answer.rstrip(b"\0").decode("utf-8", "replace").strip())


def _answer(sock: socket.socket) -> bytes:
    answer = b""
    try:
        while not answer.endswith(b"\0"):
            data = sock.recv(4096)
            if not data:
                break
            answer += data
    except ConnectionResetError:
        pass
    return answer


def parse_answer(text: str) -> ScanResult:
    """Read clamd's answer line. Anything but OK or FOUND is ScanUnavailable."""
    if "size limit exceeded" in text:
        raise ScanTooLarge()
    _, _, verdict = text.partition(": ")
    if verdict == "OK":
        return ScanResult(clean=True, signature="")
    if verdict.endswith(" FOUND"):
        return ScanResult(clean=False, signature=verdict.removesuffix(" FOUND"))
    raise ScanUnavailable(f"scanner gave no verdict: {text[:200]!r}")
