"""Sign out on every page (block B118; bsbugs BS-001, design 11.1 session policy).

The pages have no shared layout, so the control is put into every signed-in HTML page the way
the search box is (B83a). It is one bar that stays in view while the page scrolls. The button
posts to allauth's account_logout, which ends the session at once and opens the sign-in page.

TODO(design): 11.1 and 11.2a name no place for signing out; a bar at the top of every page is
the owner's request (2026-12-21). BS-UI-1 phase UI-1 may later move it into a user menu.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest, HttpResponse
from django.middleware.csrf import get_token
from django.urls import reverse
from django.utils.html import format_html

_BODY = re.compile(rb"<body\b[^>]*>", re.IGNORECASE)


def sign_out_html(request: HttpRequest) -> str:
    return format_html(
        '<form id="sign-out" method="post" action="{}">'
        '<input type="hidden" name="csrfmiddlewaretoken" value="{}">'
        '<button type="submit">Sign out</button></form>',
        reverse("account_logout"),
        get_token(request),
    )


class SignOutMiddleware:
    """Every HTML page of a signed-in person, whatever its status or role: Administration,
    refused and not-found pages too. Listed after PracticeBannerMiddleware, so the PRACTICE
    banner is still put first. Downloads and parts of pages (no <body>) pass unchanged."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        html = response.get("Content-Type", "").startswith("text/html")
        if response.streaming or not html or response.has_header("Content-Disposition"):
            return response
        if not getattr(request, "user", AnonymousUser()).is_authenticated:
            return response
        body = response.content
        found = _BODY.search(body)
        if found is None:
            return response
        at = found.end()
        response.content = body[:at] + sign_out_html(request).encode() + body[at:]
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(response.content))
        return response
