"""B15a: Company settings -> Defaults page (design 4D.3, Appendix B). AT-C16.

SAMPLE accounts only. The register is checked word for word against the design file.
"""

import html
import re
from pathlib import Path
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils import timezone
from test_b11a_signin import _account, _full_sign_in

from app.core import defaults
from app.core.access import grant_designation
from app.core.contracts import Designation, Role
from app.core.defaults_register import ENTRIES, NO_DEFAULT, SAME_AS
from app.core.models import (
    ChangeLog,
    DefaultChangeRefused,
    DefaultChangeRequest,
    DefaultSetting,
    RequestStatus,
    User,
)

pytestmark = pytest.mark.django_db
APPENDIX_B = Path(__file__).resolve().parents[1] / "docs/design/sections/Appendix_B.md"
PAGE = "/administration/company/defaults/"
REQUESTS = PAGE + "requests/"
SETTING, PROTECTED, BUILD = "Q9", "Q33", "Q19"  # one of each kind (Appendix B)


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _compliance_officer(by: User) -> tuple[User, Client]:
    user, client = _signed_in("compliance")
    grant_designation(by, user, Designation.COMPLIANCE_OFFICER)
    return user, client


def _change(client: Client, key: str, value: str, reason: str) -> int:
    return client.post(f"{PAGE}{key}/", {"value": value, "reason": reason}).status_code


def _pending(key: str) -> DefaultChangeRequest:
    return DefaultChangeRequest.objects.get(key=key, status=RequestStatus.PENDING)


def _act(client: Client, req: DefaultChangeRequest, action: str, reason: str = "") -> int:
    url = f"{REQUESTS}{req.request_id}/{action}/"
    return client.post(url, {"reason": reason}).status_code


def _logged(key: str) -> list[ChangeLog]:
    ids = [str(pk) for pk in DefaultSetting.objects.filter(key=key).values_list("pk", flat=True)]
    return list(ChangeLog.objects.filter(record_type="core.DefaultSetting", record_id__in=ids))


def test_register_matches_appendix_b() -> None:
    text = APPENDIX_B.read_text(encoding="utf-8")
    found = []
    for line in text.splitlines():
        if re.match(r"^\| (Q\d+|PD-\d+) +\|", line):
            cells = tuple(c.strip() for c in line.strip().strip("|").split("|"))
            found.append(cells if len(cells) == 6 else (*cells[:3], "", *cells[3:]))
    assert len(found) == 72
    assert [(e.key, e.name, e.value, e.where, e.design, e.kind) for e in ENTRIES] == found
    b3 = " ".join(text.split("**B.3")[1].split())
    for name in NO_DEFAULT:
        assert name.lower() in b3.lower()
    for pd, q in SAME_AS.items():
        assert defaults.lookup(pd).kind == defaults.lookup(q).kind


def test_at_c16_defaults_register() -> None:
    admin, admin_client = _signed_in("admin-a", Role.ADMINISTRATOR)
    other_admin, other_client = _signed_in("admin-b", Role.ADMINISTRATOR)
    officer, officer_client = _compliance_officer(admin)

    # Every Appendix B default appears with its kind, value and reset value; B.3 shows Unknown.
    page = admin_client.get(PAGE)
    assert page.status_code == 200
    body = page.content.decode()
    for e in ENTRIES:
        assert f"{PAGE}{e.key}/" in body
        assert html.escape(e.value if e.key not in SAME_AS else defaults.value(e.key)) in body
    # B15e plan Q5: the Cost codes row shows the cost-code system state beside Unknown.
    # B15c3b plan Q10: the Bonding capacity row shows the bonding in effect (all Unknown here).
    # B15c4a plan Q8: the State licences row shows the licence state (none recorded here).
    # B15c6a plan Q1, Q7: the Approval thresholds, rates and SAM.gov re-check window rows show
    # their state; the timing table below adds two plain Unknowns (the re-check window and,
    # B76b, the supplier rating threshold).
    # B15c6b plan Q6: the Estimate classes and accuracy bands row shows the band state.
    assert body.count("<td>Unknown</td>") == len(NO_DEFAULT) - 7 + 2
    assert "<td>Unknown – no business units yet" in body
    assert "<td>Labor: Unknown; Service: Unknown" in body
    assert "<td>Unknown eligibility – no licence recorded" in body
    assert "<td>single capacity Unknown; aggregate capacity Unknown; surety contact Unknown" in body
    assert "<td>Unknown – CSI divisions, marked assumed – no code list loaded" in body
    for kind in ("Setting", "Protected setting", "Build rule"):
        assert f"<td>{kind}</td>" in body

    # A started bid keeps its value: the Bid block stores this snapshot at bid start.
    started = defaults.snapshot()
    reset = defaults.value(SETTING)

    # A setting change needs a reason and is logged with the person and reason.
    assert _change(admin_client, SETTING, "After the scope map only (SAMPLE)", "") == 400
    assert defaults.value(SETTING) == reset
    assert (
        _change(admin_client, SETTING, "After the scope map only (SAMPLE)", "SAMPLE reason") == 302
    )
    assert defaults.value(SETTING) == "After the scope map only (SAMPLE)"
    assert defaults.current(SETTING).reset_value == reset
    rows = [r for r in _logged(SETTING) if r.field == "value" and r.old is None]
    assert [(r.new, r.person, r.reason) for r in rows][-1] == (
        "After the scope map only (SAMPLE)",
        str(admin.pk),
        "SAMPLE reason",
    )
    assert started[SETTING] == reset  # the started bid's snapshot is unchanged
    assert defaults.snapshot()[SETTING] == "After the scope map only (SAMPLE)"

    # A protected change waits for a second person; the same person cannot approve it.
    before = defaults.value(PROTECTED)
    assert _change(admin_client, PROTECTED, "30 years (SAMPLE)", "SAMPLE retention reason") == 302
    assert defaults.value(PROTECTED) == before
    req = _pending(PROTECTED)
    assert _act(admin_client, req, "approve") == 403
    assert defaults.value(PROTECTED) == before
    assert _act(officer_client, req, "approve") == 302
    approved = defaults.current(PROTECTED)
    assert (approved.value, approved.changed_by, approved.approved_by) == (
        "30 years (SAMPLE)",
        str(admin.pk),
        str(officer.pk),
    )
    assert defaults.value("PD-06") == "30 years (SAMPLE)"  # same as Q33
    reasons = {r.reason for r in _logged(PROTECTED) if r.field == "value"}
    assert "SAMPLE retention reason" in reasons

    # Another Administrator may approve instead of the Compliance Officer.
    assert _change(other_client, "Q2", "SAMPLE value", "SAMPLE reason") == 302
    assert _act(other_client, _pending("Q2"), "approve") == 403
    assert _act(admin_client, _pending("Q2"), "approve") == 302
    assert defaults.current("Q2").approved_by == str(admin.pk)
    assert started[PROTECTED] == before and started["Q2"] != "SAMPLE value"

    # Build rules are read-only.
    detail = admin_client.get(f"{PAGE}{BUILD}/").content.decode()
    assert "<form" not in detail.split("<main", 1)[1] and "read-only" in detail
    assert _change(admin_client, BUILD, "Two takeoff lists (SAMPLE)", "SAMPLE reason") == 403
    assert DefaultSetting.objects.filter(key=BUILD).count() == 1


def test_who_may_open_change_and_decide() -> None:
    admin, admin_client = _signed_in("admin", Role.ADMINISTRATOR)
    _, user_client = _signed_in("plain")
    _, officer_client = _compliance_officer(admin)
    assert Client().get(PAGE).status_code == 302  # signed out: sign-in page
    assert user_client.get(PAGE).status_code == 403
    assert officer_client.get(PAGE).status_code == 200
    shown = officer_client.get(f"{PAGE}{SETTING}/").content.decode()
    assert "<form" not in shown.split("<main", 1)[1]
    assert _change(officer_client, SETTING, "SAMPLE", "SAMPLE reason") == 403
    assert _change(user_client, SETTING, "SAMPLE", "SAMPLE reason") == 403
    assert _change(admin_client, PROTECTED, "SAMPLE", "SAMPLE reason") == 302
    assert _act(user_client, _pending(PROTECTED), "approve") == 403
    assert _act(officer_client, _pending(PROTECTED), "withdraw") == 403
    assert admin_client.get(f"{PAGE}Q99/").status_code == 404


def test_one_pending_request_decline_and_withdraw() -> None:
    admin, admin_client = _signed_in("admin", Role.ADMINISTRATOR)
    _, officer_client = _compliance_officer(admin)
    assert _change(admin_client, PROTECTED, "SAMPLE one", "SAMPLE reason") == 302
    assert _change(admin_client, PROTECTED, "SAMPLE two", "SAMPLE reason") == 409
    req = _pending(PROTECTED)
    assert _act(officer_client, req, "decline", "") == 400
    assert _act(officer_client, req, "decline", "SAMPLE decline reason") == 302
    req.refresh_from_db()
    assert (req.status, req.decision_reason) == (RequestStatus.DECLINED, "SAMPLE decline reason")
    assert _act(officer_client, req, "approve") == 409
    assert defaults.current(PROTECTED).version == 1
    assert _change(admin_client, PROTECTED, "SAMPLE three", "SAMPLE reason") == 302
    assert _act(admin_client, _pending(PROTECTED), "withdraw") == 302
    assert not DefaultChangeRequest.objects.filter(status=RequestStatus.PENDING).exists()
    assert DefaultChangeRequest.objects.count() == 2


def test_same_as_rows_share_one_value_and_unchanged_values_are_refused() -> None:
    _, admin_client = _signed_in("admin", Role.ADMINISTRATOR)
    assert _change(admin_client, "PD-05", "At the lead time only (SAMPLE)", "SAMPLE reason") == 302
    assert defaults.value("Q37") == "At the lead time only (SAMPLE)"
    assert not DefaultSetting.objects.filter(key="PD-05").exists()
    assert _change(admin_client, "Q37", "At the lead time only (SAMPLE)", "SAMPLE reason") == 400
    history = admin_client.get(f"{PAGE}PD-05/").content.decode()
    assert "same as Q37" in history and "Appendix B (seeded)" in history


def test_versions_and_decided_requests_are_never_changed_or_deleted() -> None:
    admin, admin_client = _signed_in("admin", Role.ADMINISTRATOR)
    assert _change(admin_client, SETTING, "SAMPLE", "SAMPLE reason") == 302
    old, new = DefaultSetting.objects.filter(key=SETTING).order_by("version")
    assert old.superseded_at is not None and new.superseded_at is None
    old.value = "edited"
    with pytest.raises(DefaultChangeRefused):
        old.save()
    with pytest.raises(DefaultChangeRefused):
        new.delete()
    assert _change(admin_client, PROTECTED, "SAMPLE", "SAMPLE reason") == 302
    req = _pending(PROTECTED)
    assert _act(admin_client, req, "withdraw") == 302
    req.refresh_from_db()
    req.value = "edited"
    with pytest.raises(DefaultChangeRefused):
        req.save()


def test_database_refuses_self_approval_and_changed_build_rules() -> None:
    now = timezone.now()
    common: dict[str, Any] = {
        "value": "x",
        "reset_value": "x",
        "source_ref": "Q",
        "changeable_by": "Administrator",
    }
    bad: list[dict[str, Any]] = [
        {"key": "QX1", "kind": "Protected setting", "changed_by": "7", "reason": "r",
         "approved_by": "7", "approved_at": now},
        {"key": "QX2", "kind": "Protected setting", "changed_by": "7", "reason": "r"},
        {"key": "QX3", "kind": "Build rule", "changed_by": "7", "reason": "r"},
        {"key": "QX4", "kind": "Setting", "changed_by": "7", "reason": ""},
    ]  # fmt: skip
    for fields in bad:
        with pytest.raises(IntegrityError), transaction.atomic():
            DefaultSetting.objects.create(version=1, **common, **fields)


def test_seeded_register() -> None:
    stored = {r.key: r for r in DefaultSetting.objects.all()}
    assert set(stored) == {e.key for e in ENTRIES} - set(SAME_AS)
    for e in ENTRIES:
        if e.key in stored:
            row = stored[e.key]
            assert (row.version, row.kind, row.value, row.reset_value, row.changed_by) == (
                1,
                e.kind,
                e.value,
                e.value,
                "",
            )
    snap = defaults.snapshot()
    assert set(snap) == {e.key for e in ENTRIES}
