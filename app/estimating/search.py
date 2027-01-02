"""Find anything (block B83a; design 11.2a "Find anything", 11.2 Help "the search box on
every page", 7.9b).

- A search box (Ctrl+K) at the top of every page a signed-in person opens finds a bid, page,
  Item ID, RFI, supplier, document or form number, and each result opens it.
- Results are permission-checked: bid records come only from bids the person may open (4A:
  created or on the team), so a CUI or export-controlled bid is found only by its team.
  Pages are the pages with a Help topic that the person may open; form numbers come from the
  form library, which every User reads.

TODO(design): 11.2a names what is found, not how: a case-insensitive part of a bid's name or
number, a page's Help title, an Item ID, an RFI ID, a supplier's name (Vendors, quote
leveling bidders, quote invitations), a document's file name, title or Doc ID, or a form
number. RFIs open the RFI log grid; Item IDs and Vendors have no page of their own: they open
the bid page. Results
are not capped (no number designed). Administrators open no bid (4A), so they find nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.middleware.csp import get_nonce
from django.urls import NoReverseMatch, reverse
from django.utils.html import escape

from app.core import help as helptopics
from app.core.access import is_administrator, is_user
from app.core.models import BidFile, Item, User
from app.estimating.models import Bid, Document, QuoteLevel, Rfi, SubInvitation
from app.estimating.reports import is_bid_manager

KINDS = ("Bid", "Page", "Item ID", "RFI", "Supplier", "Document", "Form number")
# Pages only some people open (their own views refuse the rest).
_PAGE_ALLOWED: dict[str, Callable[[User], bool]] = {"reports": is_bid_manager}


@dataclass(frozen=True)
class Hit:
    kind: str  # one of KINDS
    label: str
    detail: str
    url: str


def bids_for(user: User) -> list[Bid]:
    """Every bid the person may open (4A), open or closed."""
    mine = Q(created_by=user) | Q(team__user=user, team__removed_at__isnull=True)
    return list(Bid.objects.filter(mine).distinct().order_by("bid_no"))


def _pages(user: User, q: str) -> list[Hit]:
    hits = []
    for topic in helptopics.current():
        if topic.glossary or not topic.page or q not in topic.title.lower():
            continue
        allowed = _PAGE_ALLOWED.get(topic.page)
        if allowed is not None and not allowed(user):
            continue
        try:
            url = reverse(topic.page)
        except NoReverseMatch:  # a bid page: found through its bid
            continue
        hits.append(Hit("Page", topic.title, "Page", url))
    return hits


def _suppliers(bids: dict[str, Bid], q: str) -> list[Hit]:
    from app.purchasing.models import Vendor  # purchasing imports estimating

    found: dict[tuple[str, str], Hit] = {}
    vendors = Vendor.objects.filter(bid__in=bids.values()).filter(
        Q(legal_name__icontains=q) | Q(trading_names__icontains=q)
    )
    for v in vendors.order_by("legal_name"):
        bid = bids[str(v.bid_id)]
        url = reverse("bid_page", args=[bid.bid_id])
        found.setdefault((v.legal_name, url), Hit("Supplier", v.legal_name, bid.bid_no, url))
    for model, field, grid in (
        (QuoteLevel, "bidder", "quotes"),
        (SubInvitation, "vendor", "invitations"),
    ):
        rows = model.objects.filter(bid__in=bids.values(), **{f"{field}__icontains": q})
        for name, bid_id in rows.values_list(field, "bid_id").order_by(field):
            bid = bids[str(bid_id)]
            url = reverse("bid_grid", args=[bid.bid_id, grid])
            found.setdefault((name, url), Hit("Supplier", name, bid.bid_no, url))
    return list(found.values())


def _documents(bids: dict[str, Bid], q: str) -> list[Hit]:
    hits = []
    files = BidFile.objects.filter(bid_ref__in=bids, superseded=False, name__icontains=q)
    for f in files.order_by("name"):
        url = reverse("bid_documents", kwargs={"bid_ref": f.bid_ref})
        hits.append(Hit("Document", f.name, bids[f.bid_ref].bid_no, url))
    docs = Document.objects.filter(bid__in=bids.values()).filter(
        Q(doc_id__icontains=q) | Q(title__icontains=q) | Q(file_name__icontains=q)
    )
    for d in docs.order_by("doc_id"):
        bid = bids[str(d.bid_id)]
        label = f"{d.doc_id} {d.title or d.file_name}"
        hits.append(
            Hit("Document", label, bid.bid_no, reverse("bid_grid", args=[bid.bid_id, "documents"]))
        )
    return hits


def _forms(q: str) -> list[Hit]:
    from app.forms.models import FormRecord, MappedForm  # forms imports estimating

    url = reverse("library")
    hits = [
        Hit("Form number", f.form_no, f.title, url)
        for f in FormRecord.objects.filter(form_no__icontains=q).order_by("form_no")
    ]
    mapped = MappedForm.objects.filter(published_at__isnull=False, form_no__icontains=q)
    hits += [Hit("Form number", f.form_no, f.title, url) for f in mapped.order_by("form_no")]
    return hits


def search(user: AbstractBaseUser | AnonymousUser, query: str) -> list[Hit]:
    """What the person may open that matches the query, in KINDS order."""
    q = query.strip().lower()
    if not q or not isinstance(user, User) or not is_user(user) or is_administrator(user):
        return []
    bids = {str(b.bid_id): b for b in bids_for(user)}
    hits = [
        Hit("Bid", b.name, b.bid_no, reverse("bid_page", args=[b.bid_id]))
        for b in bids.values()
        if q in b.name.lower() or q in b.bid_no.lower()
    ]
    hits += _pages(user, q)
    items = Item.objects.filter(bid__in=bids.values(), item_id__icontains=q)
    for bid_id, item_id, text in items.values_list("bid_id", "item_id", "description"):
        bid = bids[str(bid_id)]
        url = reverse("bid_item", args=[bid.bid_id, item_id])  # B133
        hits.append(Hit("Item ID", item_id, f"{bid.bid_no}: {text}", url))
    for bid_id, rfi_id in Rfi.objects.filter(
        bid__in=bids.values(), rfi_id__icontains=q
    ).values_list("bid_id", "rfi_id"):
        bid = bids[str(bid_id)]
        hits.append(Hit("RFI", rfi_id, bid.bid_no, reverse("bid_grid", args=[bid.bid_id, "rfi"])))
    hits += _suppliers(bids, q) + _documents(bids, q) + _forms(q)
    return sorted(hits, key=lambda h: KINDS.index(h.kind))  # stable within a kind


def _nonce(request: HttpRequest) -> str:
    """The request's CSP nonce, generated now (a LazyNonce is falsy until first read)."""
    nonce = get_nonce(request)
    return "" if nonce is None else str(nonce)


def search_box_html(nonce: str = "", query: str = "") -> str:
    """The search box, put at the top of every page (11.2a); Ctrl+K moves to it. The
    script carries the request's CSP nonce (B98, 11.1)."""
    return (
        f'<form id="site-search" role="search" method="get" action="{reverse("search")}">'
        '<label for="site-search-q">Find a bid, page, Item ID, RFI, supplier, document or '
        "form number <small>Ctrl+K</small></label> "
        '<input id="site-search-q" name="q" type="search" aria-keyshortcuts="Control+K"'
        f' value="{escape(query)}"> '
        '<button type="submit">Find</button></form>'
        f'<script nonce="{nonce}">'
        "document.addEventListener('keydown',function(e){"
        "if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();"
        "document.getElementById('site-search-q').focus();}});</script>"
    )


class SearchBoxMiddleware:
    """Listed after FirstTimeTipMiddleware: the PRACTICE banner and the tip stay above the
    box. Signed-in Users' GETs of HTML pages answered 200 only. TODO(design): Administrators
    open no bid and find nothing (4A), so they get no box; Administration pages (read-only for
    the Users who may open them, as the Compliance Officer on Defaults) get none either."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        user = getattr(request, "user", AnonymousUser())
        if request.method != "GET" or response.status_code != 200 or response.streaming:
            return response
        if not response.get("Content-Type", "").startswith("text/html"):
            return response
        if not is_user(user) or is_administrator(user):  # Administrators find nothing (4A)
            return response
        if request.path.startswith("/administration/"):  # read-only there for Users
            return response
        body = response.content
        start = body.lower().find(b"<body")
        if start < 0:
            return response
        at = body.index(b">", start) + 1
        typed = request.GET.get("q", "") if request.path == reverse("search") else ""
        box = search_box_html(_nonce(request), typed)  # what was looked for stays in the box
        response.content = body[:at] + box.encode() + body[at:]
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(response.content))
        return response
