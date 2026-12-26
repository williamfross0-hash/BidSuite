"""Visual system, light and dark themes, print layout (block B83c; design 11.2a "Visual
system", "Same layout on every page", 11.6 Accessibility, 6.3 user_preference.theme).

- One typeface, a neutral palette with one accent colour and the same spacing everywhere:
  the colours are PALETTES below (one per theme), the rules are static/core/bidsuite.css,
  which reads them as CSS variables. stylesheet() joins the two; /style.css serves it.
- Each person chooses Light or Dark on /preferences/ (user_preference.theme, 6.3).
  ThemeMiddleware links the stylesheet into every HTML page and sets data-theme on <html>.
- Both themes meet WCAG 2.2 AA contrast (11.6): every pair in PAIRS is checked by contrast()
  (text 4.5:1, WCAG 1.4.3; borders, outlines and focus rings 3:1, WCAG 1.4.11; AT-UI10).
- Status is never shown by colour alone: see app/core/templatetags/ui.py (icon, word and
  colour together; marker cells keep their words "Unknown" / "Not verified").
- Print always uses the Light palette (paper), and the print rules hide only controls,
  never a table cell, a marker or a status (PRINT_HIDDEN).

TODO(design): 11.2a names no typeface, colours, icons or spacing: since B126 the computer's
own interface typeface (BS-UI-1; the PDF outputs keep DejaVu Sans, B62c), the palette below,
and a 0.25 rem spacing scale. 6.3 gives no default theme: Light. The person's operating-system
dark setting is not followed (the choice is theirs).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from functools import cache
from pathlib import Path

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from app.core import notify
from app.core.models import UserPreference

THEMES = ("Light", "Dark")  # 6.3 user_preference.theme
DEFAULT_THEME = "Light"  # TODO(design): no default stated
DEFAULT_SPACING = "Comfortable"  # B83d1, TODO(design): no default stated
STYLESHEET = Path(__file__).resolve().parent / "static" / "core" / "bidsuite.css"

# One accent colour (accent = links, the main button, the focus ring); stop and go are the
# status colours, unknown the amber of Unknown cells and nv the dotted Not verified outline
# (11.2). Everything else is neutral.
PALETTES: dict[str, dict[str, str]] = {
    "Light": {
        "page": "#eef1f5",
        "bg": "#ffffff",
        "surface": "#f5f7fa",
        "text": "#1f2933",
        "muted": "#52606d",
        "border": "#d5dbe3",
        "control": "#6b7785",
        "accent": "#1f4e79",
        "on-accent": "#ffffff",
        "accent-soft": "#e3ecf5",
        "focus": "#1f6fb5",
        "unknown-bg": "#ffe08a",
        "unknown-text": "#1b1e23",
        "nv": "#6a3fb5",
        "stop": "#b42318",
        "go": "#1d6b35",
    },
    "Dark": {
        "page": "#0f1215",
        "bg": "#181c21",
        "surface": "#22262d",
        "text": "#e9ebee",
        "muted": "#adb5bf",
        "border": "#3a424c",
        "control": "#8b95a3",
        "accent": "#7cb7ff",
        "on-accent": "#0d1626",
        "accent-soft": "#22344a",
        "focus": "#7cb7ff",
        "unknown-bg": "#5a4300",
        "unknown-text": "#ffe9a8",
        "nv": "#c7a8ff",
        "stop": "#ff9a8f",
        "go": "#7fd69b",
    },
}
TEXT, NON_TEXT = 4.5, 3.0  # WCAG 2.2 AA: 1.4.3 normal text; 1.4.11 non-text contrast
# (foreground, background, minimum) for every colour pair the stylesheet draws.
PAIRS: tuple[tuple[str, str, float], ...] = (
    ("text", "page", TEXT),  # B126: the page behind the white sheet
    ("muted", "page", TEXT),
    ("accent", "page", TEXT),
    ("text", "accent-soft", TEXT),  # B126: the current menu entry, the next-task card
    ("muted", "accent-soft", TEXT),
    ("accent", "accent-soft", TEXT),
    ("stop", "accent-soft", TEXT),
    ("text", "bg", TEXT),
    ("text", "surface", TEXT),
    ("muted", "bg", TEXT),
    ("muted", "surface", TEXT),
    ("accent", "bg", TEXT),  # links
    ("accent", "surface", TEXT),
    ("on-accent", "accent", TEXT),  # the main button
    ("unknown-text", "unknown-bg", TEXT),
    ("accent", "unknown-bg", TEXT),  # a link inside an Unknown cell
    ("stop", "bg", TEXT),
    ("stop", "surface", TEXT),
    ("go", "bg", TEXT),
    ("go", "surface", TEXT),
    ("control", "bg", NON_TEXT),  # field and button borders
    ("focus", "bg", NON_TEXT),
    ("focus", "surface", NON_TEXT),
    ("focus", "unknown-bg", NON_TEXT),
    ("nv", "bg", NON_TEXT),  # the dotted Not verified outline
    ("nv", "surface", NON_TEXT),
)
# What the print rules may hide (controls only): never table, th, td, tr, a marker or status.
PRINT_HIDDEN = (
    "nav",
    "#top-bar",
    "#sign-out",
    "#site-search",
    "#first-time-tip",
    "#undo",
    "#cell-status",
    "button",
)
_HTML = re.compile(rb"<html\b", re.IGNORECASE)
_HEAD_END = re.compile(rb"</head\s*>", re.IGNORECASE)


class ThemeRefused(Exception):
    """The theme was not saved; the message says what to choose."""


def luminance(colour: str) -> float:
    """WCAG relative luminance of a #rrggbb colour."""
    value = colour.lstrip("#")
    channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(first: str, second: str) -> float:
    """WCAG contrast ratio of two #rrggbb colours (1 to 21)."""
    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _variables(palette: dict[str, str]) -> str:
    return "".join(f"--{name}:{colour};" for name, colour in palette.items())


@cache
def stylesheet() -> str:
    """The palettes as CSS variables (Light on :root, Dark on [data-theme="dark"], Light again
    for print) followed by the rules of bidsuite.css."""
    light, dark = _variables(PALETTES["Light"]), _variables(PALETTES["Dark"])
    hidden = ",".join(PRINT_HIDDEN)
    return (
        f':root,[data-theme="light"]{{color-scheme:light;{light}}}\n'
        f'[data-theme="dark"]{{color-scheme:dark;{dark}}}\n'
        f"@media print{{:root,[data-theme]{{color-scheme:light;{light}}}"
        f"{hidden}{{display:none !important}}}}\n" + STYLESHEET.read_text(encoding="utf-8")
    )


@cache
def stylesheet_url() -> str:
    digest = hashlib.sha256(stylesheet().encode()).hexdigest()[:12]
    return f"{reverse('stylesheet')}?v={digest}"  # a new release gets a new address


def theme_of(user: AbstractBaseUser | AnonymousUser) -> str:
    """The person's chosen theme, or the default (also for a page before sign-in)."""
    if not user.is_authenticated:
        return DEFAULT_THEME
    chosen = UserPreference.objects.filter(user_id=user.pk).values_list("theme", flat=True).first()
    return chosen or DEFAULT_THEME


def set_theme(user: AbstractBaseUser | AnonymousUser, theme: str) -> None:
    """Keep the person's theme (a logged write of their user_preference row)."""
    if not user.is_authenticated:
        raise ThemeRefused("Sign in first")
    if theme not in THEMES:
        raise ThemeRefused("Choose Light or Dark")
    with transaction.atomic():
        pref, _ = UserPreference.objects.select_for_update().get_or_create(user_id=user.pk)
        if pref.theme != theme:
            pref.theme = theme
            pref.save()


def _look(user: AbstractBaseUser | AnonymousUser) -> tuple[str, str]:
    """Theme and grid spacing (B83d1, 6.3) in one query; the defaults before sign-in."""
    if user.is_authenticated:
        found = UserPreference.objects.filter(user_id=user.pk).values_list("theme", "grid_spacing")
        for theme, spacing in found:
            return theme, spacing
    return DEFAULT_THEME, DEFAULT_SPACING


class ThemeMiddleware:
    """Every HTML page links the stylesheet and carries the person's theme on <html>."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        html = response.get("Content-Type", "").startswith("text/html")
        if response.streaming or not html or response.has_header("Content-Disposition"):
            return response  # a download is passed on unchanged
        theme, spacing = _look(getattr(request, "user", AnonymousUser()))
        attrs = f'<html data-theme="{theme.lower()}" data-spacing="{spacing.lower()}"'
        body = _HTML.sub(attrs.encode(), response.content, count=1)
        link = f'<link rel="stylesheet" href="{stylesheet_url()}">'.encode()
        found = _HEAD_END.search(body)
        response.content = (body[: found.start()] + link + body[found.start() :]) if found else body
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(response.content))
        return response


@require_GET
def stylesheet_view(request: HttpRequest) -> HttpResponse:
    """The stylesheet (no data in it, so no sign-in needed: the sign-in page uses it too)."""
    response = HttpResponse(stylesheet(), content_type="text/css; charset=utf-8")
    response["Cache-Control"] = "public, max-age=86400"
    return response


SETTING_FIELDS = ("grid_spacing", "notify_mode", "digest_time", "digest_tz")


@require_http_methods(["GET", "POST"])
def preferences_page(request: HttpRequest) -> HttpResponse:
    """Your settings: the theme (11.2a "Each person chooses a light or a dark theme"); B83d1
    adds grid spacing and how notifications arrive (6.3, 11.2a). Each refused choice shows
    its fix next to its field (11.2a "Errors that say the fix")."""
    if not request.user.is_authenticated:
        return redirect(f"{reverse('account_login')}?next={request.path}")
    errors: dict[str, str] = {}
    if request.method == "POST":
        if "theme" in request.POST:
            try:
                set_theme(request.user, request.POST.get("theme", ""))
            except ThemeRefused as refused:
                errors["theme"] = f"That theme is not offered. {refused}."
        values = {f: request.POST[f] for f in SETTING_FIELDS if f in request.POST}
        if values and not errors:
            try:
                notify.save_settings(request.user, values)
            except notify.SettingsRefused as refused:
                errors |= refused.errors
        if not errors:
            return redirect("preferences")
    pref = notify.preference(request.user)
    context = {
        "themes": THEMES,
        "theme": theme_of(request.user),
        "spacings": notify.SPACINGS,
        "modes": notify.MODES,
        "pref": pref,
        "zones": notify.time_zones(),
        "errors": errors,
        "posted": request.POST if errors else {},
    }
    return render(request, "core/preferences.html", context, status=400 if errors else 200)
