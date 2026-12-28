"""The pay applications page (block B158; bsbugs BS-088; design 7.12, 11.2a).

/bids/<uuid>/pay-applications/            every application, and the next one to start
/bids/<uuid>/pay-applications/<uuid>/     one application: all lines in one form and one Save;
                                          POST action=save|issue|documents

Every rule is billing.py's. "documents" makes the PDF and the workbook of an issued
application, kept on the Documents page. The certification and signatures are left blank.
"""

import uuid
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from app.core.models import User
from app.core.pdflock import html_to_pdf
from app.estimating import billing, outputs, priceschedule
from app.estimating.grids import team_people
from app.estimating.models import AwardSetup, PayApplication
from app.estimating.pages import _open_bid
from app.estimating.rawdata import banner
from app.estimating.reconcile import tracked
from app.estimating.recordletters import _addressee, money
from app.estimating.typed import EntryRefused, shown
from app.exports import payworkbook
from app.rules.status import BidStatus
from app.rules.tracked import Tracked

SUMMARY = (  # Sums field, words
    ("original", "Original contract sum"),
    ("changes", "Net change by approved changes"),
    ("to_date", "Contract sum to date"),
    ("done", "Total completed and stored to date"),
    ("retainage_work", "Retainage on completed work"),
    ("retainage_stored", "Retainage on stored materials"),
    ("retainage", "Total retainage"),
    ("earned", "Total earned less retainage"),
    ("before", "Less earlier applications"),
    ("due", "Payment due now"),
    ("balance", "Balance to finish, with retainage"),
)
HEADINGS = ("Line", "Description", "Scheduled value", "Billed before", "This period",
            "Stored now", "Completed and stored", "% complete", "Balance to finish",
            "Retainage")  # fmt: skip


def percent_text(value: Tracked) -> str:
    if value.value is None:
        return "–"
    return f"{(value.value * 100).quantize(Decimal('0.1')):f} %"


def _cells(x: billing.LineSums) -> tuple[str, ...]:
    return (x.line.key, x.line.description, money(x.scheduled), money(x.previous),
            money(x.this_period), money(x.stored), money(x.done), percent_text(x.percent),
            money(x.balance), money(x.retainage))  # fmt: skip


def _context(app: PayApplication) -> dict[str, Any]:
    found = billing.sums(app)
    setup = AwardSetup.objects.filter(bid=app.bid).first()
    return {
        "bid": app.bid,
        "app": app,
        "sums": [(key, words, money(getattr(found, key))) for key, words in SUMMARY],
        "rows": [(x.line, _cells(x)) for x in found.lines],
        "headings": HEADINGS,
        "contract": setup.contract_number if setup else "",
        "work_percent": percent_text(tracked(app, "retainage_work")),
        "stored_percent": percent_text(tracked(app, "retainage_stored")),
    }


def application_html(app: PayApplication) -> str:
    bid = app.bid
    return render_to_string("estimating/pay_application_pdf.html", _context(app) | {
        "to": _addressee(bid),
        "offeror": priceschedule.offeror(bid),
        "letterhead": priceschedule.letterhead(bid),
        "marking": banner(bid),
        "draft": app.issued_at is None,
    })  # fmt: skip


def _number(value: Tracked) -> payworkbook.Cell:
    return "Unknown" if value.value is None else value.value


def workbook(app: PayApplication) -> bytes:
    found = billing.sums(app)
    head: list[list[payworkbook.Cell]] = [
        [f"Application for payment {app.number}", ""],
        ["Bid", f"{app.bid.bid_no} {app.bid.name}"],
        ["Period to", app.period_to.isoformat()],
        *[[words, _number(getattr(found, key))] for key, words in SUMMARY],
    ]
    lines: list[list[payworkbook.Cell]] = [list(HEADINGS)]
    for x in found.lines:
        lines.append([x.line.key, x.line.description, _number(x.scheduled), _number(x.previous),
                      _number(x.this_period), _number(x.stored), _number(x.done),
                      percent_text(x.percent), _number(x.balance),
                      _number(x.retainage)])  # fmt: skip
    return payworkbook.write(banner(app.bid), (
        ("Application", head, (38, 40)),
        ("Lines", lines, (12, 44, 16, 16, 16, 16, 18, 12, 18, 14)),
    ))  # fmt: skip


def documents(app: PayApplication, *, by: User) -> str:
    if app.issued_at is None:
        raise EntryRefused("issue the application first, so its figures are fixed")
    stem = f"Pay_Application_{app.number:02d}"
    for ext, data in (("pdf", html_to_pdf(application_html(app))), ("xlsx", workbook(app))):
        outputs.keep(app.bid, "pay-application", stem, ext, data, by=by)
    return "The PDF and the workbook are on Documents."


@require_http_methods(["GET", "POST"])
def pay_applications_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    error = ""
    if request.method == "POST":
        try:
            ends = date.fromisoformat(str(request.POST.get("period_to", "")))
        except ValueError:
            error = "Give the date the period ends."
        else:
            try:
                made = billing.start(bid, ends, by=user)
            except EntryRefused as refused:
                error = str(refused)
            else:
                return redirect("bid_pay_application", bid_id=bid_id, app_id=made.application_id)
    rows = billing.applications(bid)
    return render(request, "estimating/pay_applications.html", {
        "bid": bid,
        "rows": [(a, money(s.done), money(s.due)) for a, s in _with_sums(rows)],
        "awarded": bid.status == BidStatus.AWARDED.value,
        "on_team": user in team_people(bid),
        "draft": rows[-1] if rows and rows[-1].issued_at is None else None,
        "today": timezone.localdate(),
        "error": error,
    }, status=400 if error else 200)  # fmt: skip


def _with_sums(rows: list[PayApplication]) -> Iterator[tuple[PayApplication, billing.Sums]]:
    for app in rows:
        yield app, billing.sums(app)


def _entered(app: PayApplication, data: dict[str, str]) -> list[tuple[Any, ...]]:
    """(line, cells, typed work, typed stored): what was typed is kept after a refusal."""
    out = []
    for x in billing.sums(app).lines:
        n = x.line.position
        out.append((x.line, _cells(x), data.get(f"this_{n}", shown(x.this_period)),
                    data.get(f"stored_{n}", shown(x.stored))))  # fmt: skip
    return out


@require_http_methods(["GET", "POST"])
def pay_application_page(
    request: HttpRequest, bid_id: uuid.UUID, app_id: uuid.UUID
) -> HttpResponse:
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    app = billing.find(bid, app_id)
    if app is None:
        raise Http404
    error = done = ""
    data = {k: str(v).strip() for k, v in request.POST.items()}
    if request.method == "POST":
        action = data.get("action")
        try:
            if action == "documents":
                done = documents(app, by=user)
            elif action in ("save", "issue"):
                billing.save(app, data, by=user)
                done = "Saved."
                if action == "issue":
                    billing.issue(app, by=user)
                    done = "Issued. Its figures are fixed; a person signs and sends it."
            else:
                raise EntryRefused("choose an action")
        except (EntryRefused, outputs.OutputRefused) as refused:
            error = str(refused)
        app = billing.find(bid, app_id) or app
    kept = data if error else {}
    retained = {n: tracked(app, n) for n in ("retainage_work", "retainage_stored")}
    context = _context(app) | {
        "entry": _entered(app, kept),
        "missing": [] if app.issued_at else billing.missing(app),
        "period_to": kept.get("period_to", app.period_to.isoformat()),
        "retainage": {
            n: kept.get(n, "" if v.value is None else f"{(v.value * 100).normalize():f}")
            for n, v in retained.items()
        },
        "error": error,
        "done": done,
        "can_edit": app.issued_at is None and user in team_people(bid),
    }
    status = 400 if error else 200
    return render(request, "estimating/pay_application.html", context, status=status)
