"""Bid-start wizard and bid-type confirmation pages (B17b; 4B, 4D.4 A, 1A, 11.2a).

Every page needs a full sign-in (B11a middleware); Administrators get 403 (B10, 4A: their
read-only bid view is a later block). A bid page opens only for its creator and team.

1A "A work type that is off hides its bid-start choice": with service quotes on, the wizard
offers "A service quote", which leads to the service-quote start page (7.11, B33c2).
TODO(design): 4B "confirmation that data approval covers them": no per-bid data-approval
record exists yet (5.5); the categories screen says AI stays blocked on the bid.
"""

import uuid
from typing import Any

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from app.core.access import DbRoleTable, can_open_bid, is_administrator, is_user, person_id
from app.core.companysettings import work_type_enabled
from app.core.contracts import Designation
from app.core.models import BidFile, User, WorkType
from app.estimating import home, missing, navigation, reprice, steps, teaming, whatchanged
from app.estimating.bidrates import changed_rates
from app.estimating.bids import DbBidTeam, confirm_bid_type
from app.estimating.contracts import BidStartRefused, BidType, BidTypeRefused
from app.estimating.copyfrom import CopyAnswers, CopyRefused, copy_answers, start_copy
from app.estimating.evaluation import _total_text, evaluation_for
from app.estimating.grids import GridInputError
from app.estimating.latechange import decisions, review_scope
from app.estimating.missing import missing_inputs
from app.estimating.models import Bid, BidVersion
from app.estimating.parties import start_parties
from app.estimating.release import record_independent_price
from app.estimating.romplug import plug_summary
from app.estimating.snapshots import snapshot_rows
from app.estimating.transitions import record_outcome, submit, withdraw
from app.estimating.typedsnapshots import bid_size_standard, rate_lines, tier_lines
from app.estimating.wizard import (
    ADD_ROW,
    COPY,
    PARTIES,
    ROUTING_HELP,
    SCREENS,
    SESSION_KEY,
    PartiesScreen,
    TeamForm,
    add_row,
    bound,
    build_parties,
    build_start,
    copy_initial,
    copy_parties,
    derived_type,
    drop_draft,
    first_missing,
    keep,
    new_draft,
    open_draft,
    prefill,
    role_of,
    screens_for,
)
from app.rules.status import TransitionRefused


def _signed_in_user(request: HttpRequest) -> User | HttpResponse:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    if is_administrator(request.user) or not is_user(request.user):
        raise PermissionDenied("Administrators cannot open bid pages (4A)")
    if not isinstance(request.user, User):
        raise PermissionDenied
    return request.user


def _paths() -> dict[str, bool]:
    return {
        "construction": work_type_enabled(WorkType.CONSTRUCTION),
        "service": work_type_enabled(WorkType.SERVICE),
    }


@require_http_methods(["GET", "POST"])
def bid_new(request: HttpRequest) -> HttpResponse:
    """Choose what to start; only the work types switched on are offered (1A, AT-G2)."""
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    paths = _paths()
    chosen = request.POST.get("path", "")
    if request.method == "POST" and paths.get(chosen):
        if chosen == "construction":
            draft = new_draft(request.session)
            return _screen(request, "basics", draft)
        return redirect("service_quote_new")
    return render(request, "estimating/bid_new.html", {"paths": paths})


def _screen(request: HttpRequest, screen: str, draft: str) -> HttpResponse:
    """Go to a wizard screen, naming the draft while the person has more than one (BS-056)."""
    url = reverse("bid_start_screen", args=[screen])
    if len(request.session.get(SESSION_KEY, {})) > 1:
        url = f"{url}?draft={draft}"
    return redirect(url)


@require_http_methods(["GET", "POST"])
def bid_start_screen(request: HttpRequest, screen: str) -> HttpResponse:
    """One wizard screen (11.2a: a few questions per screen, where the person is)."""
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    if screen not in SCREENS and screen != PARTIES:
        raise Http404
    if not work_type_enabled(WorkType.CONSTRUCTION):
        return redirect("bid_new")
    me = person_id(user)
    draft, state = open_draft(
        request.session, request.POST.get("draft") or request.GET.get("draft", "")
    )
    screens = screens_for(state)
    order = [key for key, _ in screens]
    missing = first_missing(state, me)
    if screen not in order:  # the parties screen of a Prime bid, or before Bid basics
        return _screen(request, missing or "basics", draft)
    if missing is not None and order.index(screen) > order.index(missing):
        return _screen(request, missing, draft)
    copying = _copying(state, user)
    error = ""
    if request.method == "POST":
        keep(state, screen, request.POST)
        if screen == PARTIES and ADD_ROW in request.POST:
            add_row(state)
            return _screen(request, PARTIES, draft)
        form = bound(state, screen, me) or _fresh(screen, state, me, copying)
        if form.is_valid() and screen != "team":
            return _screen(request, screens_for(state)[order.index(screen) + 1][0], draft)
        if form.is_valid():
            primes, jv = build_parties(state)
            start = build_start(state, me)
            try:
                if copying is None:
                    bid_id = start_parties(start, by=me, primes=primes, jv=jv)
                else:  # B84c: 7.3c start from a past bid
                    bid_id = start_copy(
                        user, copying.source, copying.groups, start, primes=primes, jv=jv
                    )
            except (BidStartRefused, CopyRefused) as exc:
                error = str(exc)
            else:
                drop_draft(request.session, draft)
                return redirect("bid_page", bid_id=bid_id)
    else:
        form = bound(state, screen, me) or _fresh(screen, state, me, copying)
    context = {
        "copying": copying,
        "draft": draft,
        "screen": screen,
        "screens": screens,
        "title": dict(screens)[screen],
        "form": form,
        "help": ROUTING_HELP if screen == "routing" else {},
        "derived": derived_type(state) if screen == "team" else None,
        "contracts_lead": _lead_name(state, me) if screen == "team" else None,
        "error": error,
    }
    return render(request, "estimating/wizard.html", context, status=400 if error else 200)


def _unit(state: dict[str, Any]) -> str:
    return str((state.get("basics", {}).get("business_unit") or [""])[0])


def _copying(state: dict[str, Any], user: User) -> CopyAnswers | None:
    """B84c: the 7.3c copied answers, read again on every screen (access re-checked)."""
    chosen = state.get(COPY)
    if not chosen:
        return None
    version = BidVersion.objects.filter(pk=chosen["version"]).first()
    if version is None:
        raise Http404
    try:
        return copy_answers(user, version, chosen["groups"])
    except CopyRefused as exc:
        raise PermissionDenied(str(exc)) from None


def _fresh(screen: str, state: dict[str, Any], me: str, copying: CopyAnswers | None) -> Any:
    copied = None if copying is None else copy_initial(copying, screen)
    if screen == PARTIES:
        if copying is not None and "basics" in copying.groups:
            return PartiesScreen(role_of(state), initial=copy_parties(copying))
        return PartiesScreen(role_of(state))
    if screen == "team":
        return TeamForm(initial=copied or prefill(_unit(state), me).initial, preparer=me)
    return SCREENS[screen][1](initial=copied)


def _lead_name(state: dict[str, Any], me: str) -> str:
    lead = prefill(_unit(state), me).contracts_lead
    account = User.objects.filter(pk=int(lead)).first() if lead else None
    return "" if account is None else account.get_full_name() or account.get_username()


def _open_bid(request: HttpRequest, bid_id: uuid.UUID) -> tuple[User, Bid] | HttpResponse:
    user = _signed_in_user(request)
    if isinstance(user, HttpResponse):
        return user
    bid = Bid.objects.filter(bid_id=bid_id).select_related("routing").first()
    if bid is None:
        raise Http404
    if not can_open_bid(user, str(bid.created_by_id), str(bid_id), DbBidTeam()):
        raise PermissionDenied("not on the bid team")
    return user, bid


def _bid_context(bid: Bid) -> dict[str, Any]:
    return {
        "bid": bid,
        "bid_type": BidType(bid.bid_type).label(),
        "derived": BidType(bid.derived_bid_type).label(),
        "team": bid.team.select_related("user").order_by("user_id", "designation"),
        "categories": [c.category for c in bid.categories.order_by("category")],
        "primes": bid.primes.order_by("prime_name"),
        "jv": getattr(bid, "jv_detail", None),
        "agreements": bid.teaming_agreements.order_by("partner_name", "created_at"),
        "agreements_expired": teaming.expired(bid),  # 7.14 flag on the bid (B70b)
        "agreements_expiry_unknown": teaming.expiry_unknown(bid),
        "snapshots": snapshot_rows(bid),
        "tiers": tier_lines(bid),
        "rates": rate_lines(bid),
        "old_rate_lines": reprice.count(bid),  # BS-110
        "size_standard": bid_size_standard(bid),
        "size_as_of": next(
            (s.as_of for s in snapshot_rows(bid) if s.field_id == "company_size_status"), None
        ),
        "evaluation": evaluation_for(bid),  # B18b: 11.6 cached under (bid, revision)
        "plugs": plug_line(bid),
        "missing": missing_inputs(bid),  # 4D.2 5 Missing Inputs panel (B57c)
        "late_decisions": decisions(bid),  # 7.3 late-addendum escalation (B57c)
        "review_scope": review_scope(bid),
        # 4D.3 "Changed rates are listed for the second review" (B57d; TODO(design): no
        # second-review or price-approval page yet, so they are listed next to the steps)
        "changed_rates": {r.key for r in changed_rates(bid)},
        "not_applicable": dict(home.not_applicable(bid)),  # 11.2a group (B62a, AT-UI2)
    }


def plug_line(bid: Bid) -> str:
    """Plug count and total plug exposure, next to the HOLD reasons (7.4g §10, B55c2)."""
    s = plug_summary(bid)
    if not s.count:
        return "No plugs on this bid"
    held = f" · {s.held} still held by G-13 Plug approval" if s.held else ""
    exposure = _total_text(s.exposure)
    return f"{s.count} plug{'s' if s.count != 1 else ''} · total plug exposure {exposure}{held}"


@require_http_methods(["GET"])
def bid_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """The bid's summary: basics, routing, team, categories and the bid type state."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    return _render_bid(request, *opened)


def _render_bid(
    request: HttpRequest, user: User, bid: Bid, *, step_error: str = "", status: int = 200
) -> HttpResponse:
    from app.estimating.copypages import copy_links  # copypages imports this module

    context = _bid_context(bid) | copy_links(user, bid)
    offers = steps.start_offers(bid, person_id(user))
    context |= {
        "ready_steps": sum(1 for why in offers.values() if not why),  # B161
        "changed": whatchanged.opened(user, bid),  # B83a (11.2a "What changed")
        "due_local": home.due_local(bid),  # B122 (BS-007)
        "start_offers": offers,  # B117 (7.3b, 11.2a)
        "waiting_steps": home.waiting_steps(bid, user),
        "price_owner": steps.second_price_approver(bid) or "Pricing Approver",  # B120
        "step_error": step_error,
        # B130 (7.3c): any bid can be the template of a new one, whatever its result
        "template_link": work_type_enabled(WorkType.CONSTRUCTION)
        and not navigation.is_service(bid),
    }
    now = missing.current_step(bid)
    holds = [(h, navigation.hold_place(bid, h)) for h in evaluation_for(bid).hold_reasons]
    context |= {  # B128: what can be cleared now comes first (11.2a "How to clear a hold")
        "holds_now": [(h, p) for h, p in holds if now is not None and p.step <= now],
        "holds_later": [(h, p) for h, p in holds if now is None or p.step > now],
        "current_step": now,
        "step_pages": {n: navigation.bid_url(bid, t) for n, t in navigation.STEP_PAGES.items()},
    }
    return render(request, "estimating/bid.html", context, status=status)


@require_http_methods(["POST"])
def start_step_page(request: HttpRequest, bid_id: uuid.UUID, number: int) -> HttpResponse:
    """B117 (BS-006): "Start this step" on the bid page. The bid team starts a step once its
    start conditions hold (7.3b); accepting it stays in the Approvals inbox (7.9)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    try:
        steps.start_step(bid_id, number, by=person_id(user))
    except steps.StepRefused as refused:
        why = steps.start_offers(bid, person_id(user)).get(number) or f"{refused}."
        error = f"Step {number} was not started. {why}"
        return _render_bid(request, user, bid, step_error=error, status=400)
    return redirect(f"{reverse('bid_page', args=[bid_id])}#step-{number}")


@require_http_methods(["GET", "POST"])
def bid_type_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """The Contracts Lead confirms the derived bid type, or changes it with a reason
    (4D.4 A, AT-E28). Others see the button disabled with the reason (11.2a)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    allowed = DbRoleTable().holds(person_id(user), Designation.CONTRACTS_LEAD)
    error, status = "", 200
    if request.method == "POST":
        try:
            confirm_bid_type(
                bid_id,
                BidType(request.POST.get("bid_type", "")),
                by=person_id(user),
                reason=request.POST.get("reason", ""),
            )
        except ValueError:
            error, status = "Choose one of the four bid types.", 400
        except BidTypeRefused as exc:
            error, status = str(exc), 403 if not allowed else 400
        else:
            return redirect("bid_page", bid_id=bid_id)
    context = _bid_context(bid) | {
        "allowed": allowed,
        "types": [(t.value, t.label()) for t in BidType],
        "error": error,
        "entered": request.POST,
    }
    return render(request, "estimating/bid_type.html", context, status=status)


@require_http_methods(["GET", "POST"])
def bid_status_page(request: HttpRequest, bid_id: uuid.UUID) -> HttpResponse:
    """Submit the bid with its receipt evidence, or record AWARDED / NOT AWARDED with the
    notice or tabulation (5.3, B25a); withdraw it, or record release check 17 (5.3, 5.6,
    B25b). A refusal shows every reason (11.2a)."""
    opened = _open_bid(request, bid_id)
    if isinstance(opened, HttpResponse):
        return opened
    user, bid = opened
    errors: tuple[str, ...] = ()
    status = 200
    if request.method == "POST":
        action = request.POST.get("action", "")
        file_id = request.POST.get("file", "")
        try:
            if action == "submit":
                submit(bid, file_id, by=user)
            elif action in ("awarded", "not_awarded"):
                record_outcome(bid, awarded=action == "awarded", notice_file_id=file_id, by=user)
            elif action == "withdraw":
                withdraw(bid, file_id, by=user)
            elif action == "independent_price":
                req_id = request.POST.get("req_id", "").strip()
                record_independent_price(bid, file_id, by=user, req_id=req_id)
            else:
                raise Http404
        except TransitionRefused as exc:
            errors, status = exc.result.reasons, 400
        except GridInputError as exc:
            errors, status = tuple(exc.errors.values()), 400
        else:
            return redirect("bid_page", bid_id=bid_id)
    files = BidFile.objects.filter(bid_ref=str(bid.bid_id), superseded=False).order_by("name")
    context = _bid_context(bid) | {"files": files, "errors": errors}
    return render(request, "estimating/bid_status.html", context, status=status)
