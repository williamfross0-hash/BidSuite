"""Home pages (block B62a; design 7.9, 11.2 Home, 11.2a): My Bids at "/" and the
Approvals inbox; B82b1 adds Practice bids (11.2 Home, 11.2a); B82c2 adds the Help
walkthroughs on a practice bid (11.2a "Walkthroughs"); B83a adds the search results page
(11.2a "Find anything"). Users only (Administrators
get 403, 4A); one main action per page.

TODO(design): 11.2a "Help on every page": the Help module (10.6a) is not built; each page
carries a "Help for this page" link to its own help section, written from 7.9 and 11.2a.
"""

from django.contrib.auth.views import redirect_to_login
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core import notify
from app.core import walkthroughs as wt
from app.core.access import is_administrator
from app.core.models import User
from app.estimating import deadlines, guide, home, practice, reports, search
from app.estimating.models import LATE_CHANGE_CHOICES
from app.estimating.pages import _paths, _signed_in_user


@require_http_methods(["GET"])
def my_bids(request: HttpRequest) -> HttpResponse:
    """My Bids (AT-E18, AT-UI1): each open bid on one row, items waiting on me first."""
    if request.user.is_authenticated and is_administrator(request.user):
        return redirect("administration")  # B94: Administrators have no bid pages (4A)
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    rows = home.my_bids(user)
    found = guide.guide(user, rows)  # B127: what to do, most pressing first
    context = {
        "rows": [(r, found.on(r.bid)) for r in rows],
        "guide": found,
        "paths": _paths(),
        "waiting": sum(1 for r in rows if r.waiting_on_me),
        "inbox_count": len(home.inbox(user)),
        "unread": unread(user),
        "reports": reports.is_bid_manager(user),  # B62c: Reports under Home (7.9b)
    }
    return render(request, "estimating/my_bids.html", context)


@require_http_methods(["GET", "POST"])
def approvals(request: HttpRequest) -> HttpResponse:
    """Approvals inbox (AT-E19): items waiting for my designations; approving records my
    name, the designation, today's date and an evidence file of the bid."""
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    errors: dict[str, str] = {}
    if request.method == "POST":
        key = request.POST.get("item", "")
        try:
            if request.POST.get("action") == "return":  # B138 (7.3b, BS-023)
                home.send_back(user, key, reason=request.POST.get("return_reason", ""))
                return redirect("approvals")
            home.approve(
                user,
                key,
                evidence=request.POST.get("evidence", ""),
                decision=request.POST.get("decision", ""),
                note=request.POST.get("note", "").strip(),
            )
        except home.InboxRefused as refused:
            errors[key] = str(refused)
        else:
            return redirect("approvals")
    items = home.inbox(user)
    context = {
        "items": [(i, home.current_files(i.bid), errors.get(i.key, "")) for i in items],
        "errors": errors,
        "other_errors": [e for k, e in errors.items() if k not in {i.key for i in items}],
        "late_choices": LATE_CHANGE_CHOICES,
    }
    return render(request, "estimating/approvals.html", context, status=400 if errors else 200)


@require_http_methods(["GET", "POST"])
def notifications(request: HttpRequest) -> HttpResponse:
    """Notifications (block B62b, design 11.6, 11.2a): my deadline notices, unread first;
    the main action marks one as read. Only the person's own notices are shown."""
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    if request.method == "POST":
        picked = request.POST.get("notice", "")
        if not (deadlines.mark_read(user, picked) or notify.mark_read(user, picked)):
            return HttpResponse("That notice is not one of yours.", status=404)
        return redirect("notifications")
    rows = [(n, deadlines.local_due(n)) for n in deadlines.notices(user)]
    context = {
        "rows": rows,
        "others": notify.notifications(user),  # B83d1: ordinary and waiting-on-you
        "unread": unread(user),
        "pending": notify.pending_count(user),
        "pref": notify.preference(user),
    }
    return render(request, "estimating/notifications.html", context)


def unread(user: User) -> int:
    """Unread deadline notices and arrived notifications (B83d1)."""
    return deadlines.unread_count(user) + notify.unread_count(user)


@require_http_methods(["GET", "POST"])
def practice_bids(request: HttpRequest) -> HttpResponse:
    """Practice bids (B82b1, 11.2a): the SAMPLE bids to practise on and the person's own
    practice bids; the main action starts one and opens its bid page."""
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    error = ""
    if request.method == "POST":
        try:
            bid = practice.start(user, request.POST.get("sample", ""))
        except practice.PracticeRefused as refused:
            error = str(refused)
        else:
            return redirect("bid_page", bid.bid_id)
    context = {
        "samples": practice.SAMPLES,
        "bids": practice.practice_bids(user),
        "error": error,
        "words": practice.BANNER_WORDS,
        "construction": _paths()["construction"],
    }
    return render(request, "estimating/practice_bids.html", context, status=400 if error else 200)


@require_http_methods(["GET"])
def walkthroughs(request: HttpRequest) -> HttpResponse:
    """Help → Walkthroughs (B82c2, 11.2a): one walkthrough for each main task."""
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    return render(request, "estimating/walkthroughs.html", {"walkthroughs": wt.WALKTHROUGHS})


@require_http_methods(["GET"])
def walkthrough(request: HttpRequest, key: str) -> HttpResponse:
    """One walkthrough, each step linked for the person's newest practice bid; with no
    practice bid it starts with Start a practice bid (/practice/)."""
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    found = wt.find(key)
    if found is None:
        raise Http404
    mine = practice.practice_bids(user)
    bid = mine[0] if mine else None
    steps = [{"step": s, "url": wt.url(s, bid.bid_id if bid else None)} for s in found.steps]
    context = {"walkthrough": found, "bid": bid, "steps": steps, "start": wt.START_PRACTICE}
    return render(request, "estimating/walkthrough.html", context)


@require_http_methods(["GET"])
def search_page(request: HttpRequest) -> HttpResponse:
    """B83a (11.2a "Find anything"): results of the search box, each opening its record;
    only what the person may open. Administrators open no bid (4A) and find nothing."""
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    query = request.GET.get("q", "")
    hits = search.search(request.user, query)
    context = {"query": query.strip(), "hits": hits, "kinds": search.KINDS}
    return render(request, "estimating/search.html", context)
