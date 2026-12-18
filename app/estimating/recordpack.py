"""Bid-team report B8 Bid record pack (block B63d1; design 7.9b B8, 4C Downloads, 11.6
Retention and purge, AT-RP14).

run_pack(user, bid) builds one zip, in a temporary file, holding:
- MANIFEST.csv: each file with its kind, version, SHA-256, size, categories, marking and
  retention end date;
- MARKING.txt when the bid carries a marking banner (CUI / FCI / Export-controlled);
- files/r<revision>_<name>: every revision of every file of the bid (uploads and generated
  outputs, 4C document register), copied byte for byte; a stored file that is missing or no
  longer matches its register SHA-256 refuses the pack (as B13b's zip);
- records/<Bid Raw Data>.xlsx: the bid's records (7.9a export).
The pack follows the 4C download rules: B13b's access check (signed out, Administrator,
not on the bid team), a refusal is logged, and a run is one report_run row (format zip, the
zip's hash) plus one download-log row "report:B8:<run_id>" listing every file.

B74c: the retention end date is the bid's retention clock (app.core.retention.end_date, B74a):
the date, or "Unknown – <why>" while the clock has not started, the bid is on legal hold or
a period is Unknown. The company period (Q33) is shown as read from the Defaults page.
TODO(design): 11.6 gives one clock per bid; every file and the records share its end date.
TODO(design): 7.9b B8 "every record of the bid": the Bid Raw Data workbook (7.9a) and, B79b2,
records/messages.csv with every 7.9c bid_message row (sent, scheduled, cancelled and
refused by the mail server), text kept exactly as sent (no spreadsheet escaping), times in
the bid's time zone. With no messages the CSV is left out and the head line says none.
TODO(design): 7.9b B8 "CUI files keep their marking banner": files stay unchanged (4C); the
banner is in MARKING.txt, on the manifest's first line and in each file's Marking column.
"""

import csv
import hashlib
import io
import re
import tempfile
import zipfile
from collections.abc import Mapping
from datetime import datetime
from typing import IO
from zoneinfo import ZoneInfo

from django.utils import timezone

from app.core import defaults, downloads, retention
from app.core.audit import record_download
from app.core.files import files_root
from app.core.models import BidFile, User
from app.estimating import cuidesignation, rawdata
from app.estimating.models import Bid, BidMessage, BidOutput, ReportRun
from app.estimating.reports import BidReport, ReportRefused, ReportTable, register_bid

KEY = "B8"
RETENTION_KEY = "Q33"
MANIFEST_HEADERS = (
    "File",
    "Kind",
    "Version",
    "SHA-256",
    "Size (bytes)",
    "Categories",
    "Marking",
    "Retention end date",
)
CHUNK = 1024 * 1024
MESSAGES_NAME = "records/messages.csv"
MESSAGE_HEADERS = (
    "Message ID", "Package", "Supplier", "Invitation ID", "Kind", "Recipient", "Subject",
    "Body (exact text)", "Attachments (Document ID | name | SHA-256)", "Drafted by AI (EST-23)",
    "AI call ID", "Approved by", "Approved at", "Scheduled at", "Sent by", "Sent at",
    "Cancelled at", "Cancel reason", "Mail-server response", "Bounce", "Competitor flags (5.6)",
)  # fmt: skip


def _safe(name: str) -> str:
    """A zip member name from an uploaded file name: no folders, no leading dots."""
    return re.sub(r"[^A-Za-z0-9._ -]", "_", name).lstrip(". ") or "file"


def _marking(categories: list[str]) -> str:
    return " / ".join(c for c in rawdata.BANNER_CATEGORIES if c in categories)


def _copy(archive: zipfile.ZipFile, row: BidFile, member: str) -> bool:
    """Copy the stored file into the zip unchanged; False if missing or its hash differs."""
    root = files_root().resolve()
    path = (root / row.path).resolve()
    if root not in path.parents or not path.is_file():
        return False
    digest = hashlib.sha256()
    add_to_hash = digest.update  # hash while copying (as B13b)
    info = zipfile.ZipInfo(member, date_time=timezone.localtime(row.uploaded_at).timetuple()[:6])
    info.compress_type = zipfile.ZIP_STORED
    with path.open("rb") as source, archive.open(info, "w", force_zip64=True) as out:
        while chunk := source.read(CHUNK):
            add_to_hash(chunk)
            out.write(chunk)
    return digest.hexdigest() == row.sha256


def _version(row: BidFile, outputs: dict[int, str]) -> str:
    state = "Superseded" if row.superseded else "Current"
    made = f", generated for bid version {outputs[row.file_id]}" if row.file_id in outputs else ""
    return f"revision {row.revision} ({state}){made}"


def retention_text(bid: Bid) -> str:
    """The bid's retention end date (11.6), or Unknown with the reason; never guessed."""
    ends = retention.end_date(str(bid.bid_id))
    if ends.ends_on is None:
        return f"Unknown – {ends.why} (11.6)"
    return ends.ends_on.isoformat()


def manifest_rows(bid: Bid, rows: list[BidFile]) -> list[tuple[str, ...]]:
    """One manifest row per stored file revision of the bid (member name first)."""
    ends = retention_text(bid)
    outputs = {
        o.file_id: f"v{o.version.seq}"
        for o in BidOutput.objects.filter(bid=bid).select_related("version")
    }
    return [
        (
            f"files/r{row.revision}_{_safe(row.name)}",
            "Generated output" if row.file_id in outputs else "Uploaded file",
            _version(row, outputs),
            row.sha256,
            str(row.size),
            ", ".join(row.categories) or "None",
            _marking(row.categories),
            ends,
        )
        for row in rows
    ]


def messages_csv(bid: Bid) -> tuple[bytes, int]:
    """B79b2: every bid_message row of the bid (7.9c), oldest first, and how many."""
    zone = ZoneInfo(bid.due_tz)

    def when(at: datetime | None) -> str:
        return at.astimezone(zone).isoformat(timespec="seconds") if at else ""

    rows = BidMessage.objects.filter(bid=bid).select_related("approved_by", "sent_by")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(MESSAGE_HEADERS)
    count = 0
    for m in rows.order_by("created_at", "message_id"):
        files = "; ".join(f"{a['file_id']} | {a['name']} | {a['sha256']}" for a in m.attachments)
        writer.writerow((
            m.message_id, m.package, m.vendor, m.invitation_id, m.kind, m.recipient, m.subject,
            m.body, files, "Yes" if m.drafted_by_ai else "No", m.ai_call_id,
            m.approved_by.get_username(), when(m.approved_at), when(m.scheduled_at),
            m.sent_by.get_username() if m.sent_by else "", when(m.sent_at),
            when(m.cancelled_at), m.cancel_reason, m.server_response, m.bounce,
            ", ".join(m.competitor_flags),
        ))  # fmt: skip
        count += 1
    return out.getvalue().encode("utf-8"), count


def _manifest_csv(lines: list[tuple[str, ...]], head: list[str]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    for line in head:
        writer.writerow((line,))
    writer.writerow(MANIFEST_HEADERS)
    writer.writerows(lines)
    return out.getvalue().encode("utf-8")


def run_pack(user: User, bid: Bid) -> tuple[ReportRun, IO[bytes], str]:
    """B8: the bid record pack as an open temporary file (the caller sends and closes it)."""
    ref = str(bid.bid_id)
    try:
        downloads._check(user, ref, f"report:{KEY}:{ref}")  # 4C rules; refusal is logged
    except downloads.DownloadRefused as refused:
        raise ReportRefused(f"The bid record pack was refused: {refused.reason}.") from refused
    now = timezone.now()
    marking = rawdata.banner(bid)
    rows = list(BidFile.objects.filter(bid_ref=ref).order_by("name", "revision"))
    lines = manifest_rows(bid, rows)
    records = rawdata.export_raw_data(bid, user.get_username())
    records_name = f"records/{rawdata.file_name(bid)}"
    lines.append(
        (
            records_name,
            "Bid records (Bid Raw Data, 7.9a)",
            f"made {timezone.localtime(now).isoformat(timespec='seconds')}",
            hashlib.sha256(records).hexdigest(),
            str(len(records)),
            ", ".join(sorted(c.category for c in bid.categories.all())) or "None",
            marking,
            retention_text(bid),
        )
    )
    messages, held = messages_csv(bid)
    if held:
        lines.append(
            (
                MESSAGES_NAME,
                "Sent messages (bid_message, 7.9c)",
                f"made {timezone.localtime(now).isoformat(timespec='seconds')}, {held} message(s)",
                hashlib.sha256(messages).hexdigest(),
                str(len(messages)),
                ", ".join(sorted(c.category for c in bid.categories.all())) or "None",
                marking,
                retention_text(bid),
            )
        )
    head = [f"Bid record pack – {bid.bid_no} – {bid.name}"]
    if marking:
        head.insert(0, f"Marking: {marking}")
        head[1:1] = [f"{k}: {v}" for k, v in cuidesignation.lines(bid)]  # B107 (4C)
    period = defaults.value(RETENTION_KEY, now).strip() or "Unknown"
    head += [
        f"Made {timezone.localtime(now).isoformat(timespec='seconds')} by {user.get_username()}",
        f"Company retention period (Q33): {period}; the longer of it and the contract's "
        "regulatory period applies from the clock start (11.6)",
        f"Sent messages (7.9c): {held} held in {MESSAGES_NAME}"
        if held
        else "Sent messages (7.9c): none held",
    ]
    spool = tempfile.TemporaryFile()
    with zipfile.ZipFile(spool, "w") as archive:
        archive.writestr("MANIFEST.csv", _manifest_csv(lines, head))
        if marking:
            block = "".join(f"{k}: {v}\r\n" for k, v in cuidesignation.lines(bid))
            archive.writestr(
                "MARKING.txt", f"{marking}\r\n{block}Every file of this bid: {marking}\r\n"
            )
        bad = [
            r.file_id
            for r, line in zip(rows, lines, strict=False)
            if not _copy(archive, r, line[0])
        ]
        archive.writestr(records_name, records)
        if held:
            archive.writestr(MESSAGES_NAME, messages)
    files = [{"file_id": r.file_id, "name": r.name, "sha256": r.sha256} for r in rows]
    if bad:
        spool.close()
        record_download(
            user.pk,
            f"report:{KEY}:{ref}",
            allowed=False,
            bid_id=ref,
            detail={"reason": "stored file missing or does not match its hash", "failed": bad},
        )
        raise ReportRefused("A stored file of this bid is missing or does not match its hash.")
    spool.seek(0)
    digest = hashlib.sha256()
    add_to_zip_hash = digest.update
    while chunk := spool.read(CHUNK):
        add_to_zip_hash(chunk)
    spool.seek(0)
    run = ReportRun.objects.create(
        report=KEY,
        format="zip",
        filters={"bid": ref},
        user=user,
        at=now,
        file_sha256=digest.hexdigest(),
    )
    record_download(
        user.pk,
        f"report:{KEY}:{run.run_id}",
        allowed=True,
        bid_id=ref,
        detail={"format": "zip", "sha256": digest.hexdigest(), "files": files},
    )
    return run, spool, f"{KEY}_{bid.bid_no}_{timezone.localtime(now):%Y%m%d_%H%M}.zip"


def manifest(user: User, bid: Bid, filters: Mapping[str, str]) -> ReportTable:
    """B8 as listed in the registry: the manifest of stored files (the pack is the zip)."""
    rows = list(BidFile.objects.filter(bid_ref=str(bid.bid_id)).order_by("name", "revision"))
    return ReportTable(
        KEY, "Bid record pack", bid.bid_no, MANIFEST_HEADERS, tuple(manifest_rows(bid, rows))
    )


register_bid(BidReport(KEY, "Bid record pack", manifest, (), formats=("zip",)))
