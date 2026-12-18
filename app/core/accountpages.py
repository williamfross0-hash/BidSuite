"""Administration -> Accounts (design 4A "Manage users", 11.1; block B93).

accounts_page: the account-review report (11.1: active accounts, last sign-in, designations,
flagged after the set period) and, when local accounts are allowed, "Add a local account".
account_page: one account; disable or enable, unlock, reset password, reset MFA, grant or
revoke designations. account_review_csv: the report as CSV for the SSP (download logged).
Administrators only; every change is audited by app.core.accounts and app.core.access.
"""

import csv
import io

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from app.core import accounts
from app.core.access import grant_designation, is_administrator, person_id, revoke_designation
from app.core.audit import record_download
from app.core.contracts import Designation, NotPermitted, Role
from app.core.models import DesignationGrant, User
from app.core.signin import unlock_account


def _admin(request: HttpRequest) -> User | HttpResponse:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    if not is_administrator(request.user):
        raise PermissionDenied("Administrators only")
    return request.user


def _list_context(error: str = "", entered: dict[str, str] | None = None) -> dict[str, object]:
    return {
        "rows": accounts.review(),
        "flag_days": accounts.flag_days(),
        "local_allowed": accounts.local_accounts_allowed(),
        "roles": [Role.USER.value, Role.ADMINISTRATOR.value],
        "error": error,
        "entered": entered or {},
    }


@require_http_methods(["GET", "POST"])
def accounts_page(request: HttpRequest) -> HttpResponse:
    me = _admin(request)
    if isinstance(me, HttpResponse):
        return me
    if request.method == "GET":
        return render(request, "core/accounts.html", _list_context())
    post = request.POST
    try:
        made = accounts.create_local(
            me, username=post.get("username", ""), name=post.get("name", ""),
            email=post.get("email", ""), role=post.get("role", ""),
            password=post.get("password", ""),
        )  # fmt: skip
    except NotPermitted as refused:
        entered = {k: post.get(k, "") for k in ("username", "name", "email", "role")}
        return render(request, "core/accounts.html", _list_context(str(refused), entered),
                      status=400)  # fmt: skip
    return redirect("account_detail", account_id=made.pk)


DONE = {
    "disabled": "Account disabled; its open sessions were ended.",
    "enabled": "Account enabled.",
    "unlocked": "Account unlocked.",
    "password": "Password reset; give it to the person safely.",  # pragma: allowlist secret
    "mfa": "Authenticator removed; the person enrols again at next sign-in.",
    "granted": "Designation granted.",
    "revoked": "Designation revoked.",
}


def _cell(value: str) -> str:
    """A text cell a spreadsheet will not run as a formula (CSV injection)."""
    return "'" + value if value.startswith(accounts.FORMULA_START) else value


def _one_context(account: User, me: User, error: str = "", done: str = "") -> dict[str, object]:
    grants = DesignationGrant.objects.filter(user=account, revoked_at__isnull=True)
    held = {g.designation for g in grants}
    return {
        "account": account,
        "grants": grants.order_by("designation"),
        "can_grant": [d.value for d in Designation if d.value not in held],
        "is_local": account.account_kind == "Local",
        "can_reset": account.account_kind == "Local"
        and not account.break_glass
        and account.pk != me.pk,
        "error": error,
        "done": done,
    }


@require_http_methods(["GET", "POST"])
def account_page(request: HttpRequest, account_id: int) -> HttpResponse:
    me = _admin(request)
    if isinstance(me, HttpResponse):
        return me
    account = get_object_or_404(User, pk=account_id)
    if request.method == "GET":
        done = DONE.get(request.GET.get("done", ""), "")
        return render(request, "core/account.html", _one_context(account, me, done=done))
    post, action, done = request.POST, request.POST.get("action", ""), ""
    reason = post.get("reason", "")
    try:
        if action in ("disable", "enable"):
            accounts.set_active(me, account, action == "enable", reason)
            done = f"{action}d"
        elif action == "unlock":
            unlock_account(me, account)
            done = "unlocked"
        elif action == "password":
            accounts.reset_password(me, account, post.get("password", ""), reason)
            done = "password"
        elif action == "mfa":
            accounts.reset_mfa(me, account, reason)
            done = "mfa"
        elif action == "grant":
            value = post.get("designation", "")
            if value not in {d.value for d in Designation}:
                raise NotPermitted("choose a designation")
            grant_designation(me, account, Designation(value))
            done = "granted"
        elif action == "revoke":
            grant_id = post.get("grant", "")
            if not grant_id.isdecimal():
                raise NotPermitted("choose a designation to revoke")
            grant = get_object_or_404(DesignationGrant, pk=int(grant_id), user=account)
            revoke_designation(me, grant)
            done = "revoked"
        else:
            raise NotPermitted("unknown action")
    except NotPermitted as refused:
        account.refresh_from_db()
        return render(request, "core/account.html", _one_context(account, me, str(refused)),
                      status=400)  # fmt: skip
    return redirect(reverse("account_detail", args=[account.pk]) + f"?done={done}")


@require_GET
def account_review_csv(request: HttpRequest) -> HttpResponse:
    file_ref = "account-review"
    if not request.user.is_authenticated or not is_administrator(request.user):
        person = person_id(request.user) if request.user.is_authenticated else ""
        record_download(person, file_ref, allowed=False, detail={"reason": "not an Administrator"})
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        raise PermissionDenied("Administrators only")
    rows = accounts.review()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["User name", "Name", "Kind", "Role", "Active", "Locked",
                     "Last sign-in (UTC)", "Designations", "Flagged"])  # fmt: skip
    for r in rows:
        a = r.account
        writer.writerow([
            _cell(a.username), _cell(a.get_full_name()), a.account_kind, a.role,
            "Yes" if a.is_active else "No", "Yes" if a.locked_at else "No",
            r.last_sign_in.isoformat(timespec="minutes") if r.last_sign_in else "Never",
            "; ".join(r.designations), "Yes" if r.flagged else "No",
        ])  # fmt: skip
    record_download(person_id(request.user), file_ref, allowed=True,
                    detail={"rows": len(rows)})  # fmt: skip
    response = HttpResponse(out.getvalue(), content_type="text/csv; charset=utf-8")
    name = f"bidsuite-account-review-{timezone.localdate().isoformat()}.csv"
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    response["Cache-Control"] = "no-store"
    return response
