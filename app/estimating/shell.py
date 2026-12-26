"""The quick menu on every page (block B126; design 11.2a "Same layout on every page",
bsbugs BS-005).

The pages have no shared layout file, so the menu is put into every signed-in HTML page the
way the search box (B83a) and the top bar (B118) are. navigation.menu() decides what is in
it; templates/estimating/quick_menu.html draws it. The menu is plain links and <details>, so
it works without JavaScript; the short script only opens and closes it on a narrow window,
keeps the current entry in view and opens the folded part a link points into.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest, HttpResponse
from django.middleware.csp import get_nonce
from django.template.loader import render_to_string

from app.core.models import User
from app.estimating import navigation

_BODY = re.compile(rb"<body\b[^>]*>", re.IGNORECASE)
# Sign-in and account set-up pages: the person cannot open another page until they are done.
_SIGN_IN = re.compile(r"^/accounts/(?!password/change/)")


def menu_html(request: HttpRequest, user: User) -> str:
    match = request.resolver_match
    name = (match.url_name or "") if match is not None else ""
    found = navigation.menu(user, name, dict(match.kwargs) if match is not None else {})
    if found is None:
        return ""
    nonce = get_nonce(request)
    context = {"menu": found, "nonce": "" if nonce is None else str(nonce)}
    return render_to_string("estimating/quick_menu.html", context)


class QuickMenuMiddleware:
    """Every HTML page of a signed-in person, refused and not-found pages too, so there is
    always a way on. Listed after SignOutMiddleware: the top bar stays first."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        html = response.get("Content-Type", "").startswith("text/html")
        if response.streaming or not html or response.has_header("Content-Disposition"):
            return response
        user = getattr(request, "user", AnonymousUser())
        if not isinstance(user, User) or not user.is_authenticated or user.must_change_password:
            return response
        if _SIGN_IN.match(request.path):
            return response
        body = response.content
        found = _BODY.search(body)
        if found is None:
            return response
        at = found.end()
        response.content = body[:at] + menu_html(request, user).encode() + body[at:]
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(response.content))
        return response
