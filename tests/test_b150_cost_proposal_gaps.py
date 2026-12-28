"""B150: threshold page (BS-072), cost-proposal price, workbook and price-schedule tie (BS-073)."""

import io
from decimal import Decimal
from typing import Any

import pytest
from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret
from django.test import Client
from openpyxl import load_workbook

from app.estimating import thresholds
from app.exports import costworkbook


def test_b150_workbook_writes_amounts_and_never_formulas() -> None:
    data = costworkbook.write(
        "SAMPLE-1", "CUI", [["Direct material", "=1+1", Decimal("2.50")], ["X", "", "Unknown"]]
    )
    ws = load_workbook(io.BytesIO(data)).worksheets[0]
    assert ws["A1"].value == "CUI" and ws.cell(ws.max_row, 1).value == "CUI"
    assert ws["B4"].data_type == "s" and ws["B4"].value == "=1+1"
    assert ws["C4"].value == 2.5 and ws["C5"].value == "Unknown"


def test_b150_threshold_page_is_administrators_only(
    client: Client, db: None, django_user_model: Any
) -> None:
    user = django_user_model.objects.create_user("sample-b150", password="x" * 20)
    client.force_login(user)
    assert client.get("/administration/thresholds/").status_code in (302, 403)
    assert thresholds.CERTIFIED_DATA


def test_b150_threshold_page_adds_and_checks_a_row(
    client: Client, db: None, django_user_model: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core import access
    from app.estimating.models import THRESHOLD_DATE_RULES, RegulatoryThreshold

    user = django_user_model.objects.create_user("sample-admin", password="x" * 20)
    TOTP.activate(user, generate_totp_secret())
    client.force_login(user)
    monkeypatch.setattr(access, "is_administrator", lambda u: True)
    monkeypatch.setattr(thresholds, "is_administrator", lambda u: True)
    url = "/administration/thresholds/"
    row = {"action": "add", "key": thresholds.CERTIFIED_DATA, "amount": "1000",
           "baseline_basis": thresholds.CODIFIED}  # fmt: skip
    assert client.post(url, row).status_code == 302
    saved = RegulatoryThreshold.objects.order_by("-created_at").first()
    assert saved is not None
    check = {"action": "check", "threshold_id": str(saved.pk), "official_source": "SAMPLE source",
             "url": "https://www.acquisition.gov/sample", "checked_date": "2026-01-02",
             "citation": "SAMPLE 1", "date_rule": THRESHOLD_DATE_RULES[0],
             "effective_from": "2026-01-01"}  # fmt: skip
    assert client.post(url, check).status_code == 302
    assert "Checked by" in client.get(url).content.decode()
