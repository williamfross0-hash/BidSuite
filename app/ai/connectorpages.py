"""Administration -> AI connectors (design 10.0, 10.1, 10.5; B87).

/administration/ai-connectors/ (ai_connectors): Administrators add, test, enable, disable,
make default, rotate the key of, and remove AI connectors through app.ai.registry. On the
Enclave profile an Administrator enters the CUI/ITAR mark's written basis and a Compliance
Officer confirms it (the program records the statement; it cannot verify that a service is
compliant). A Compliance Officer who is not an Administrator sees the page to confirm marks.

Keys are write-only: the page shows the last four characters, never the key.

Presets only fill the form. The ten connector types are the design's (10.0); the extra
presets (Mistral, xAI, DeepSeek, Faradex AI) are services reached through "Other
OpenAI-compatible". Every preset address is Not verified: the Administrator checks it on
the provider's own site and runs Test connection.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from app.ai import keys, production, registry
from app.ai.clients import DEFAULT_BASE_URL
from app.ai.contracts import DataLocation, OutputMode, Service
from app.ai.models import AiConnector
from app.config.signin import SecurityProfile
from app.core.access import DbRoleTable, is_administrator, person_id
from app.core.contracts import Designation, NotPermitted
from app.core.signin import policy

if TYPE_CHECKING:
    from app.core.models import User


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    service: Service
    base_url: str
    note: str


NOT_VERIFIED = "Address Not verified; check it on the provider's site and run Test connection."
PRESETS: tuple[Preset, ...] = (
    *(
        Preset(s.name.lower(), s.value, s, DEFAULT_BASE_URL.get(s, ""), NOT_VERIFIED)
        for s in Service
        if s is not Service.OTHER
    ),
    Preset("mistral", "Mistral AI", Service.OTHER, "https://api.mistral.ai/v1", NOT_VERIFIED),
    Preset("xai", "xAI (Grok)", Service.OTHER, "https://api.x.ai/v1", NOT_VERIFIED),
    Preset("deepseek", "DeepSeek", Service.OTHER, "https://api.deepseek.com/v1", NOT_VERIFIED),
    Preset(
        "faradex",
        "Faradex AI",
        Service.OTHER,
        "",
        "Not verified: no public API address or documentation was found (2026-12-17). Enter"
        " the address Faradex gives you. Whether it may receive CUI is not stated here; on the"
        " Enclave profile only a Compliance Officer's confirmed CUI/ITAR mark allows that.",
    ),
    Preset("other", Service.OTHER.value, Service.OTHER, "", "Enter the service's address."),
)
BY_KEY = {p.key: p for p in PRESETS}
KEY_FILE_HELP = (
    "The key could not be stored or read: this install's AI key file is missing or does not"
    " match. On the host, run sudo bidsuite status and check the AI key file; nothing was saved."
)
ROW_ACTIONS = frozenset(
    {"test", "enable", "disable", "default", "remove", "rotate", "basis", "confirm", "unmark"}
)


def _user(request: HttpRequest) -> User:
    return cast("User", request.user)


def _is_compliance(request: HttpRequest) -> bool:
    return DbRoleTable().holds(person_id(_user(request)), Designation.COMPLIANCE_OFFICER.value)


def _budget(text: str) -> int | None:
    text = text.strip()
    if not text:
        return None
    if not text.isdecimal():
        raise registry.RegistryRefused("The monthly token budget is a whole number, or blank.")
    return int(text)


def _add(request: HttpRequest) -> str:
    post = request.POST
    try:
        service = Service(post.get("service", ""))
        location = DataLocation(post.get("data_location", ""))
        mode = OutputMode(post["output_mode"]) if post.get("output_mode") else None
    except ValueError:
        raise registry.RegistryRefused(
            "Choose a service, where data goes and an output mode."
        ) from None
    row = registry.add(
        _user(request),
        name=post.get("name", ""),
        service=service,
        model=post.get("model", ""),
        data_location=location,
        base_url=post.get("base_url", ""),
        key=post.get("key", ""),
        key_header=post.get("key_header", ""),
        output_mode=mode,
        image_input=post.get("image_input") == "on",
        data_location_text=post.get("data_location_text", ""),
        monthly_token_budget=_budget(post.get("monthly_token_budget", "")),
    )
    return f"Added {row.name}. It stays disabled until you enable it; run Test connection first."


def _why(row: AiConnector, ok: bool) -> str:
    return "" if ok or not row.test_failure else f" {row.test_failure}."


def _row_action(request: HttpRequest, action: str) -> str:
    user = _user(request)
    row = get_object_or_404(AiConnector, pk=request.POST.get("connector"))
    timeout = production.timeout_seconds()
    if action == "test":
        ok = registry.test_connection(user, row, production.clients(), timeout)
        return f"Test connection {'succeeded' if ok else 'failed'}: {row.name}.{_why(row, ok)}"
    if action == "rotate":
        ok = registry.rotate_key(
            user, row, request.POST.get("key", ""), production.clients(), timeout
        )
        return (
            f"Key replaced for {row.name}; test call {'succeeded' if ok else 'failed'}."
            f"{_why(row, ok)}"
        )
    simple = {
        "enable": registry.enable,
        "disable": registry.disable,
        "default": registry.make_default,
        "remove": registry.remove,
        "confirm": registry.confirm_mark,
    }
    if action in simple:
        simple[action](user, row)
    elif action == "basis":
        registry.set_mark_basis(user, row, request.POST.get("basis", ""))
    else:
        registry.remove_mark(user, row, request.POST.get("reason", ""))
    return f"Done: {action} on {row.name}."


@transaction.non_atomic_requests  # B142: a new key is committed before the worker tests it
@require_http_methods(["GET", "POST"])
def ai_connectors(request: HttpRequest) -> HttpResponse:
    """Each registry action is its own transaction (the change and its log rows together)."""
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    admin = is_administrator(request.user)
    compliance = _is_compliance(request)
    if not (admin or compliance):
        raise PermissionDenied
    error = ""
    if request.method == "POST":
        action = request.POST.get("action", "")
        try:
            if action == "add":
                message = _add(request)
            elif action in ROW_ACTIONS:
                message = _row_action(request, action)
            else:
                raise registry.RegistryRefused("Choose an action.")
        except (registry.RegistryRefused, NotPermitted) as refused:
            error = str(refused)
        except keys.KeyFileMissing, keys.KeyUnreadable:
            error = KEY_FILE_HELP
        else:
            request.session["ai_connectors_message"] = message
            return redirect("ai_connectors")
    preset = BY_KEY.get(request.GET.get("preset", ""), None)
    form: dict[str, str] = {
        "name": preset.label if preset else "",
        "service": preset.service.value if preset else "",
        "base_url": preset.base_url if preset else "",
    }
    if error:
        fields = ("name", "service", "model", "base_url", "key_header", "output_mode")
        more = ("image_input", "data_location", "data_location_text", "monthly_token_budget")
        form = {f: request.POST.get(f, "") for f in (*fields, *more)}
    rows = AiConnector.objects.order_by("removed_at", "name")
    return render(
        request,
        "ai/connectors.html",
        {
            "admin": admin,
            "compliance": compliance,
            "enclave": policy().profile is SecurityProfile.ENCLAVE,
            "rows": rows,
            "presets": PRESETS,
            "preset": preset,
            "services": list(Service),
            "locations": list(DataLocation),
            "modes": list(OutputMode),
            "error": error,
            "form": form,
            "message": request.session.pop("ai_connectors_message", ""),
            "none_enabled": not rows.filter(enabled=True, removed_at=None).exists(),
        },
        status=400 if error else 200,
    )
