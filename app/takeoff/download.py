"""Download takeoff workbook (design 8.5, 8.7, 4C, 6.1, 5.3; block B38b).

    /bids/<bid_id>/takeoff/workbook/download/   GET: the bid's takeoff workbook (.xlsx)

- Only the bid team downloads it (estimating.pages._open_bid); Administrators and outsiders
  get 403, signed-out visitors go to sign-in. Every download, allowed or refused, is one
  download-log row (file_ref "workbook:takeoff:<bid>"); an allowed one records the file
  name, the SHA-256 of the exact bytes sent, the label and the template version (8.5 "Every
  download is logged with the file hash (6.1)").
- File name (8.5): Takeoff_<bid name>_<YYYY-MM-DD>.xlsx, the date added only when the bid
  name does not already contain it; characters other than A-Z a-z 0-9 . _ - become "_", as
  the estimate workbook's name (B26a).
- Stored status (5.3, B37 follow-up): when the exported workbook is READY FOR QUOTING and
  no status is stored yet, the Takeoff workbook machine moves DRAFT → READY through
  app.rules.status.require_transition and a TakeoffWorkbookStatus row keeps the file hash.
  5.3 has no way back, so a stored READY stays (TODO(design), BLOCKNOTES B38b).

The QA run is made once per download and passed to export_workbook, so the label written in
the file, the label logged and the stored status agree.
"""

import hashlib
import uuid
from datetime import date

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.utils import timezone
from django.views.decorators.http import require_GET

from app.core.audit import record_download
from app.core.models import User
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.rules.status import Machine, TakeoffStatus, TransitionEvidence, require_transition
from app.takeoff import qa
from app.takeoff.models import TakeoffWorkbookStatus
from app.takeoff.workbook import TEMPLATE_VERSION, export_workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SAFE = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-")


def file_ref(bid_id: uuid.UUID | str) -> str:
    return f"workbook:takeoff:{bid_id}"


def file_name(
    bid: Bid, today: date | None = None, *, stem: str = "Takeoff", ending: str = "xlsx"
) -> str:
    """8.5: Takeoff_<bid name>_<YYYY-MM-DD>.xlsx; the date only when the name lacks it.
    TODO(design): "it" is read as the download date (company local date)."""
    day = (today or timezone.localdate()).isoformat()
    name = bid.name.strip()
    dated = name if day in name else f"{name}_{day}"
    return "".join(c if c in SAFE else "_" for c in f"{stem}_{dated}.{ending}")


def stored_status(bid: Bid) -> TakeoffStatus:
    """The stored Takeoff workbook status: DRAFT until a READY workbook was exported."""
    row = TakeoffWorkbookStatus.objects.filter(bid=bid).first()
    return TakeoffStatus(row.status) if row is not None else TakeoffStatus.DRAFT


class _NoAuthority:
    """The takeoff transition needs no designation (5.3)."""

    def holds(self, person: str, designation: str) -> bool:
        return False


def store_ready(bid: Bid, report: qa.QaReport, by: User, sha256: str) -> bool:
    """Store READY FOR QUOTING for this export when its QA run is ready and the bid is still
    DRAFT. Returns True when this export moved the status. The rules engine decides
    (require_transition raises TransitionRefused if the evidence does not allow it)."""
    if report.label is not TakeoffStatus.READY or stored_status(bid) is TakeoffStatus.READY:
        return False
    by_name = {r.name: r for r in report.rows}
    evidence = TransitionEvidence(
        in_scope_items_have_quantity_or_rfi=not by_name[qa.QUANTITY].blocks,
        qa_checks_pass_or_explained=not any(r.blocks for r in report.rows),
        assumptions_complete=not by_name[qa.ASSUMPTIONS].blocks,
    )
    require_transition(
        Machine.TAKEOFF, TakeoffStatus.DRAFT, TakeoffStatus.READY, evidence, _NoAuthority()
    )
    TakeoffWorkbookStatus.objects.create(
        bid=bid,
        status=TakeoffStatus.READY.value,
        ready_at=timezone.now(),
        ready_sha256=sha256,
        created_by=by,
    )
    return True


@require_GET
def download(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponseBase:
    """The Download takeoff workbook action of the bid's Takeoff page (8.7)."""
    ref = file_ref(bid_id)
    try:
        opened = _open_bid(request, bid_id)
    except PermissionDenied:
        record_download(getattr(request.user, "pk", ""), ref, allowed=False, bid_id=str(bid_id),
                        detail={"reason": "not on the bid team"})  # fmt: skip
        raise
    if isinstance(opened, HttpResponse):
        record_download("", ref, allowed=False, bid_id=str(bid_id),
                        detail={"reason": "signed out"})  # fmt: skip
        return opened
    user, bid = opened
    report = qa.run(bid)
    data = export_workbook(bid, user.username, report)
    sha256 = hashlib.sha256(data).hexdigest()
    name = file_name(bid)
    with transaction.atomic():
        moved = store_ready(bid, report, user, sha256)
        detail = {
            "name": name,
            "sha256": sha256,
            "size": len(data),
            "label": str(report.label),
            "template_version": TEMPLATE_VERSION,
            "status_stored": moved,
        }
        record_download(user.pk, ref, allowed=True, bid_id=str(bid.bid_id), detail=detail)
    response = HttpResponse(data, content_type=XLSX)
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response
