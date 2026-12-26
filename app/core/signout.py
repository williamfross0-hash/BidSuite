"""Sign out on every page (block B118; bsbugs BS-001, design 11.1 session policy).

The pages have no shared layout, so the control is put into every signed-in HTML page the way
the search box is (B83a). It is one bar that stays in view while the page scrolls. The button
posts to allauth's account_logout, which ends the session at once and opens the sign-in page.

B126 (BS-005): the bar is the page header: the program's name (home), the Menu button of a
narrow window, "Test instance" when two-factor sign-in is waived, the person's name, and Sign
out. The search box is drawn inside it (bidsuite.css).

TODO(design): 11.1 and 11.2a name no place for signing out; a bar at the top of every page is
the owner's request (2026-12-21).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import cast

from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest, HttpResponse
from django.middleware.csrf import get_token
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import SafeString

from app.core.models import User

_BODY = re.compile(rb"<body\b[^>]*>", re.IGNORECASE)


def sign_out_html(request: HttpRequest) -> SafeString:
    return format_html(
        '<form id="sign-out" method="post" action="{}">'
        '<input type="hidden" name="csrfmiddlewaretoken" value="{}">'
        '<button type="submit">Sign out</button></form>',
        reverse("account_logout"),
        get_token(request),
    )


def top_bar_html(request: HttpRequest) -> str:
    from app.core.installsettings import mfa_waived  # installsettings imports the models

    user = cast("User", request.user)  # the middleware lets only signed-in people through
    return format_html(
        '<header id="top-bar"><a id="brand" href="{}">BidSuite</a>'
        '<button type="button" id="menu-toggle" aria-controls="quick-menu" aria-expanded="false"'
        ' hidden>Menu</button>{}<a id="who" href="{}">{}</a>{}</header>',
        reverse("home"),
        format_html('<strong id="test-instance">{}</strong>', "Test instance, 2FA off")
        if mfa_waived()
        else "",
        reverse("preferences"),
        user.get_full_name() or user.get_username(),
        sign_out_html(request),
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
        response.content = body[:at] + top_bar_html(request).encode() + body[at:]
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(response.content))
        return response
