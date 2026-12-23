"""The bid's PO and subcontract packages, and one package's release (design 9.8, 5.3, 4D.5
G-15; B91c).

B52b and B53a built the services (app.purchasing.releasechecks, app.purchasing.release); the
buyout workbook was their only screen. These pages show them:

- packages_page: every package of the bid with its 5.3 status in words and how many of its
  9.8 checks still fail; a person adds a package here (B92a, packages.add_package).
- package_page: one package's 15 checks, each worked out now, with the person's mark. A
  person marks a check Not applicable or Confirmed with a reason (and an evidence file where
  9.8 asks for one), moves the package to READY FOR AUTHORIZED RELEASE (gate G-15), and
  releases it with the uploaded issuance evidence (5.3), and puts items in it while it is on
  hold (B92a). The services refuse what the design
  refuses; the page shows their reasons.

Nothing is sent to a supplier here: releasing records that the package was issued, with the
evidence of issue; the person issues it.

TODO(design): 9.8 names no page; the checklist is "listed on the package" (4D.5 G-15).
"""

import uuid
from typing import Any

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.access import person_id
from app.estimating.award import state as award_state
from app.estimating.home import current_files
from app.estimating.pages import _open_bid
from app.purchasing import initialbuild, packages, releasechecks
from app.purchasing import release as releasing
from app.purchasing.contracts import PackageKind, PurchasingStartRefused
from app.purchasing.models import CheckMark, PoPackage, PurchasingItem, PurchasingWorkbook
from app.rules.status import BidStatus, PoStatus

REFUSED = (
    releasing.ReleaseRefused,
    releasechecks.ReleaseCheckRefused,
    PurchasingStartRefused,
    packages.PackageRefused,
)
WORDS = {
    PoStatus.HOLD.value: "On hold until its checks pass",
    PoStatus.READY.value: "Ready to release",
    PoStatus.RELEASED.value: "Released",
    PoStatus.CLOSED.value: "Closed",
    PoStatus.WITHDRAWN.value: "Withdrawn",
}


@require_http_methods(["GET", "POST"])
def packages_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = ""
    if request.method == "POST":  # B92a: a person adds a package
        post = request.POST
        try:
            if post.get("action") == "start":  # B124 (9.1 Initial Build, G-14)
                initialbuild.start_purchasing(bid.bid_id, by=person_id(user))
                return redirect("bid_packages", bid_id=bid.bid_id)
            made = packages.add_package(
                bid.bid_id, post.get("package_id", ""), post.get("kind", ""),
                by=person_id(user), title=post.get("title", ""),
                recipient=post.get("recipient", ""),
            )  # fmt: skip
            return redirect("bid_package", bid_id=bid.bid_id, package_id=made.package_id)
        except REFUSED as refused:
            error = str(refused)
    rows = []
    for package in PoPackage.objects.filter(bid=bid).order_by("package_id"):
        open_ = package.status in (PoStatus.HOLD.value, PoStatus.READY.value)
        failing = len(releasing.gate(bid.bid_id, package.package_id)) if open_ else 0
        rows.append({"package": package, "words": WORDS.get(package.status, package.status),
                     "failing": failing, "open": open_})  # fmt: skip
    setup = award_state(bid)
    awarded = bid.status == BidStatus.AWARDED.value
    context = {
        "bid": bid,
        "rows": rows,
        "error": error,
        "kinds": [k.value for k in PackageKind],
        "started": PurchasingWorkbook.objects.filter(bid=bid).exists(),
        "waits": setup.reasons if awarded else ("The bid is not awarded yet",),
    }
    return render(request, "purchasing/packages.html", context, status=400 if error else 200)


def _act(bid_id: uuid.UUID, package_id: str, by: str, post: Any) -> None:
    action = post.get("action", "")
    if action == "mark":
        number, how = post.get("check_no", ""), post.get("how", "")
        if how not in {m.value for m in CheckMark}:
            raise releasechecks.ReleaseCheckRefused("choose Not applicable or Confirmed")
        releasechecks.mark(
            bid_id, package_id, int(number) if number.isdecimal() else 0, CheckMark(how),
            by=by, reason=post.get("reason", ""),
            evidence_file_id=post.get("evidence", "") or None,
        )  # fmt: skip
    elif action == "item":  # B92a
        packages.put_in_package(bid_id, post.get("item_id", ""), package_id, by=by)
    elif action == "ready":
        releasing.set_ready(bid_id, package_id, by=by)
    elif action == "release":
        evidence = post.get("evidence", "")
        if not evidence:
            raise releasing.ReleaseRefused("choose the issuance evidence file", [])
        releasing.release(bid_id, package_id, by=by, evidence_file_id=evidence)
    else:
        raise releasing.ReleaseRefused("choose an action", [])


@require_http_methods(["GET", "POST"])
def package_page(request: HttpRequest, bid_id: uuid.UUID, package_id: str) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    package = PoPackage.objects.filter(bid=bid, package_id=package_id).first()
    if package is None:
        raise Http404
    error, failed = "", []
    if request.method == "POST":
        try:
            _act(bid.bid_id, package_id, person_id(user), request.POST)
            return redirect("bid_package", bid_id=bid.bid_id, package_id=package_id)
        except REFUSED as refused:
            error = str(refused)
            failed = list(getattr(refused, "checks", []))
        package.refresh_from_db()
    try:
        checks = releasechecks.checklist(bid.bid_id, package_id)
        gate = releasing.gate(bid.bid_id, package_id)
    except REFUSED as refused:
        checks, gate, error = [], [], error or str(refused)
    context = {
        "bid": bid, "package": package, "words": WORDS.get(package.status, package.status),
        "checks": checks, "gate": gate, "error": error, "failed": failed,
        "files": current_files(bid), "hold": package.status == PoStatus.HOLD.value,
        "ready": package.status == PoStatus.READY.value, "marks": [m.value for m in CheckMark],
        "items": PurchasingItem.objects.filter(bid=bid, package_id=package_id).order_by("item_id"),
        "loose": PurchasingItem.objects.filter(bid=bid, active=True, package_id__isnull=True)
        .order_by("item_id"),
    }  # fmt: skip
    return render(request, "purchasing/package.html", context, status=400 if error else 200)
