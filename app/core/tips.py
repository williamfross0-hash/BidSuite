"""First-time tips (block B82c1; design 11.2a "First-time tips", 6.3 user_preference).

- The first three times a person opens a page, a short tip explains it, with Don't show
  again; tips are remembered per person (user_preference.tips, 6.3).
- The tip is the first sentence of the page's Help topic (help_topic, B82a), so Help and the
  tip never disagree; a page with no Help topic has no tip.
- FirstTimeTipMiddleware puts the tip at the start of the body of each page a signed-in
  person opens (GET, HTML, 200); the PRACTICE banner (B82b1) still comes first.

TODO(design): 11.2a does not say what a tip says or which pages have one: the tip is the first
sentence of the page's Help topic; pages without a Help topic get none until one is
published. "Opens a page" is read as a successful GET of that page (a refused POST shown
again is not an opening).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.db import transaction
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.middleware.csrf import get_token
from django.urls import reverse
from django.utils.html import escape
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods

from app.core import help as helptopics
from app.core.models import UserPreference

TIP_OPENS = 3  # 11.2a "the first three times a person opens a page" (Build rule)
_SENTENCE = re.compile(r"^(.+?[.!?])(?:\s|$)", re.DOTALL)
_BODY = re.compile(rb"<body[^>]*>", re.IGNORECASE)


class TipRefused(Exception):
    """The tip change was refused; the message says why."""


@dataclass(frozen=True)
class Tip:
    page: str
    text: str
    opens: int  # this opening's number, 1 to TIP_OPENS


def tip_text(page: str) -> str | None:
    """The first sentence of the page's Help topic, or None when the page has none."""
    topics = helptopics.for_page(page) if page else []
    if not topics:
        return None
    body = topics[0].body.strip()
    found = _SENTENCE.match(body)
    return found.group(1) if found else body


def _signed_in(user: AbstractBaseUser | AnonymousUser) -> bool:
    return bool(user.is_authenticated)


def _pk(user: AbstractBaseUser | AnonymousUser) -> int:
    return int(str(user.pk))


def opened(user: AbstractBaseUser | AnonymousUser, page: str) -> Tip | None:
    """The person opened the page: count it and return the tip to show, or None after the
    third opening, after Don't show again, or when the page has no tip."""
    if not _signed_in(user):
        return None
    text = tip_text(page)
    if text is None:
        return None
    with transaction.atomic():
        pref, _ = UserPreference.objects.select_for_update().get_or_create(user_id=_pk(user))
        state = pref.tips.get(page) or {}
        opens = int(state.get("opens", 0))
        if state.get("dismissed") or opens >= TIP_OPENS:
            return None
        pref.tips = {**pref.tips, page: {"opens": opens + 1, "dismissed": False}}
        pref.save()
    return Tip(page, text, opens + 1)


def dismiss(user: AbstractBaseUser | AnonymousUser, page: str) -> None:
    """Don't show again: the page's tip is never shown to this person again."""
    if not _signed_in(user):
        raise TipRefused("Sign in first")
    if tip_text(page) is None:
        raise TipRefused("That page has no tip")
    with transaction.atomic():
        pref, _ = UserPreference.objects.select_for_update().get_or_create(user_id=_pk(user))
        opens = int((pref.tips.get(page) or {}).get("opens", 0))
        pref.tips = {**pref.tips, page: {"opens": opens, "dismissed": True}}
        pref.save()


def tip_html(request: HttpRequest, tip: Tip) -> str:
    help_url = f"{reverse('help')}?page={escape(tip.page)}"
    return (
        f'<aside id="first-time-tip" role="note" aria-label="Tip for this page">'
        f"<p><strong>Tip</strong> <small>{tip.opens} of {TIP_OPENS}</small>: "
        f'{escape(tip.text)} <a href="{help_url}">More in Help</a></p>'
        f'<form method="post" action="{reverse("tip_dismiss")}">'
        f'<input type="hidden" name="csrfmiddlewaretoken" value="{escape(get_token(request))}">'
        f'<input type="hidden" name="page" value="{escape(tip.page)}">'
        f'<input type="hidden" name="next" value="{escape(request.get_full_path())}">'
        f'<button type="submit">Don\'t show again</button></form></aside>'
    )


class FirstTimeTipMiddleware:
    """Listed after PracticeBannerMiddleware, so the PRACTICE banner is still put first."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        html = response.get("Content-Type", "").startswith("text/html")
        match = getattr(request, "resolver_match", None)
        page = (match.url_name or "") if match is not None else ""
        if request.method != "GET" or response.status_code != 200 or response.streaming:
            return response
        if not html or not page or page == "tip_dismiss":
            return response
        tip = opened(getattr(request, "user", AnonymousUser()), page)
        if tip is None:
            return response
        body = response.content
        found = _BODY.search(body)
        at = found.end() if found else 0
        response.content = body[:at] + tip_html(request, tip).encode() + body[at:]
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(response.content))
        return response


@require_http_methods(["POST"])
def dismiss_page(request: HttpRequest) -> HttpResponse:
    """POST page=<URL name>, next=<path>: Don't show again, then back to the page."""
    try:
        dismiss(request.user, request.POST.get("page", ""))
    except TipRefused as refused:
        return HttpResponse(str(refused), status=403 if "Sign in" in str(refused) else 400)
    target = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        target = "/"
    return HttpResponseRedirect(target)
