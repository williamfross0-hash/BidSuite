"""B15c2: labor rate card and service process rate card (design 4D.3, 4D.6). AT-C14 company part.

SAMPLE accounts, SAMPLE units, SAMPLE classifications and SAMPLE rates only.
"""

from datetime import date
from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from test_b11a_signin import _account, _full_sign_in

from app.core import companysettings as cs
from app.core import ratecards as rc
from app.core.companysettings import SettingRefused
from app.core.contracts import Role
from app.core.models import (
    AuditEvent,
    AuditKind,
    BusinessUnit,
    ChangeLog,
    CompanySettingChangeRefused,
    RateCard,
    RateCardLine,
    User,
)
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db
LABOR = "/administration/company/rate-cards/labor/"
SERVICE = "/administration/company/rate-cards/service/"
D1, D2, D3 = date(2026, 1, 1), date(2026, 7, 1), date(2027, 1, 1)


def _signed_in(name: str, role: Role = Role.USER) -> tuple[User, Client]:
    user, secret = _account(name, role=role)
    client = Client()
    assert _full_sign_in(client, user, secret)
    return user, client


def _unit(admin: User, code: str) -> None:
    cs.add_unit(admin, code, f"SAMPLE {code}", "SAMPLE City", "", "SAMPLE setup")


def _labor(
    rows: list[tuple[str, str, str, str]],
    *,
    name: str = "SAMPLE labor card",
    unit: str = "",
    start: str = "2026-01-01",
    end: str = "",
    reason: str = "SAMPLE rates",
) -> dict[str, str]:
    data = {
        "name": name,
        "unit": unit,
        "effective_from": start,
        "effective_to": end,
        "reason": reason,
    }
    for n, (key, base, fringe, burden) in enumerate(rows, start=1):
        data |= {f"key_{n}": key, f"base_{n}": base, f"fringe_{n}": fringe, f"burden_{n}": burden}
    return data


def _service(rows: list[tuple[str, str, str, str]], **kw: str) -> dict[str, str]:
    data = _labor(
        [],
        name=kw.get("name", "SAMPLE service card"),
        unit=kw.get("unit", ""),
        start=kw.get("start", "2026-01-01"),
    )
    for n, (process, test, unit, rate) in enumerate(rows, start=1):
        data |= {f"process_{n}": process, f"test_{n}": test, f"unit_{n}": unit, f"base_{n}": rate}
    return data


def _by_key(rows: list[rc.CompanyRate]) -> dict[str, rc.CompanyRate]:
    return {r.key: r for r in rows}


def test_at_c14_company_rate_card() -> None:
    """AT-C14 (company rate card part, B15c Q7): a new bid copies the company rows in effect
    on its start day, each value marked source "Company rate card" with the card name and
    as-of date; a later card version never changes rows already copied, and a bid starting
    later gets the new rows. The bid-side copy, change and refresh are the Bid block's."""
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    _unit(admin, "SAMPLE-A")
    first = _labor([("SAMPLE Pipefitter", "52.10", "18.40", "35"), ("SAMPLE Helper", "", "", "")])
    assert client.post(f"{LABOR}new/", first).status_code == 302

    copied = _by_key(rc.rates_in_effect("SAMPLE-A", date(2026, 3, 2), "Labor"))
    fitter = copied["SAMPLE Pipefitter"]
    assert fitter.base_rate == Tracked(Decimal("52.1"), Marker.NONE, source_ref=rc.SOURCE, as_of=D1)
    assert fitter.burden_pct.value == Decimal("0.35")  # burden stored as a fraction
    assert (fitter.source, fitter.card_name, fitter.as_of) == (rc.SOURCE, "SAMPLE labor card", D1)
    helper = copied["SAMPLE Helper"]  # a blank rate reads Unknown, never zero
    assert helper.base_rate.marker is Marker.UNKNOWN and helper.base_rate.value is None
    assert helper.burden_pct.marker is Marker.UNKNOWN

    # A new version from 2026-07-01 closes the first card the day before.
    second = _labor(
        [("SAMPLE Pipefitter", "55.00", "19.00", "36")],
        name="SAMPLE labor 2026b",
        start="2026-07-01",
        reason="SAMPLE new agreement",
    )
    assert client.post(f"{LABOR}new/", second).status_code == 302
    old = RateCard.objects.get(name="SAMPLE labor card")
    assert old.effective_to == date(2026, 6, 30)
    assert fitter.base_rate.value == Decimal("52.1")  # rows already copied are unchanged
    before = _by_key(rc.rates_in_effect("SAMPLE-A", date(2026, 6, 30), "Labor"))
    after = _by_key(rc.rates_in_effect("SAMPLE-A", D2, "Labor"))
    assert before["SAMPLE Pipefitter"].base_rate.value == Decimal("52.1")
    assert after["SAMPLE Pipefitter"].base_rate.value == Decimal("55")
    assert after["SAMPLE Pipefitter"].card_name == "SAMPLE labor 2026b"
    assert "SAMPLE Helper" not in after
    assert rc.rates_in_effect("SAMPLE-A", date(2025, 12, 31)) == []  # no card: Unknown

    page = client.get(LABOR).content.decode()
    assert "SAMPLE Pipefitter" in page and "35 %" in page and "Unknown" in page


def test_effective_dates_must_not_overlap() -> None:
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    _unit(admin, "SAMPLE-A")
    line = [("SAMPLE Fitter", "50", "10", "30")]
    assert (
        client.post(f"{LABOR}new/", _labor(line, start="2026-07-01", end="2026-12-31")).status_code
        == 302
    )
    for start, end in [
        ("2026-12-01", ""),
        ("2026-01-01", "2026-07-01"),
        ("2026-08-01", "2026-09-01"),
    ]:
        response = client.post(f"{LABOR}new/", _labor(line, start=start, end=end))
        assert response.status_code == 409
        assert "must not overlap" in response.content.decode()
    # Before and after the closed card are fine; so is the same dates for another scope.
    assert (
        client.post(f"{LABOR}new/", _labor(line, start="2026-01-01", end="2026-06-30")).status_code
        == 302
    )
    assert client.post(f"{LABOR}new/", _labor(line, start="2027-01-01")).status_code == 302
    assert (
        client.post(f"{LABOR}new/", _labor(line, unit="SAMPLE-A", start="2026-08-01")).status_code
        == 302
    )
    # An open card that starts on or after the new start is not closed: overlap refused.
    assert client.post(f"{LABOR}new/", _labor(line, start="2026-12-31")).status_code == 409
    assert (
        client.post(f"{LABOR}new/", _labor(line, start="2026-03-01", end="2026-02-01")).status_code
        == 400
    )
    # Labor and service cards are separate scopes.
    svc = _service([("Passivation", "None", "EA", "120")], start="2026-07-01")
    assert client.post(f"{SERVICE}new/", svc).status_code == 302


def test_unit_card_wins_over_all_units_card() -> None:
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    _unit(admin, "SAMPLE-A")
    _unit(admin, "SAMPLE-B")
    assert (
        client.post(f"{LABOR}new/", _labor([("SAMPLE Fitter", "50", "10", "30")])).status_code
        == 302
    )
    assert (
        client.post(
            f"{LABOR}new/",
            _labor([("SAMPLE Fitter", "60", "10", "30")], unit="SAMPLE-B", name="SAMPLE B card"),
        ).status_code
        == 302
    )
    a = rc.rates_in_effect("SAMPLE-A", D2, "Labor")
    b = rc.rates_in_effect("SAMPLE-B", D2, "Labor")
    assert a[0].base_rate.value == Decimal("50") and a[0].card_name == "SAMPLE labor card"
    assert b[0].base_rate.value == Decimal("60") and b[0].card_name == "SAMPLE B card"
    with pytest.raises(SettingRefused):
        rc.rates_in_effect("SAMPLE-X", D2)  # not in company settings


def test_burden_is_a_fraction_and_rates_not_negative() -> None:
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    for burden in ("101", "-5", "abc", "35.123"):
        response = client.post(f"{LABOR}new/", _labor([("SAMPLE Fitter", "50", "10", burden)]))
        assert response.status_code == 400, burden
    assert (
        client.post(f"{LABOR}new/", _labor([("SAMPLE Fitter", "-1", "10", "30")])).status_code
        == 400
    )
    assert not RateCard.objects.exists()
    # The service functions apply the same rules to lines not from the form.
    bad = rc.LineInput(
        "SAMPLE Fitter",
        "HR",
        Tracked(Decimal(50), Marker.NONE),
        Tracked(Decimal(1), Marker.NONE),
        Tracked(Decimal("1.5"), Marker.NONE),
    )
    with pytest.raises(SettingRefused, match="fraction"):
        rc.save_card(admin, "Labor", None, "SAMPLE", D1, None, [bad], "SAMPLE")
    # 0 entered is Known zero with the card's reason; 100 % is a burden of 1.
    assert (
        client.post(f"{LABOR}new/", _labor([("SAMPLE Fitter", "50", "0", "100")])).status_code
        == 302
    )
    line = RateCardLine.objects.get()
    _, fringe, stored_burden = rc.line_values(line)
    assert fringe == Tracked.known_zero("SAMPLE rates")
    assert stored_burden.value == Decimal(1)
    # The database refuses a burden above 1 even without the service function.
    card = RateCard.objects.get()
    row = RateCardLine(card=card, key="SAMPLE other", unit="HR", as_of=D1)
    setattr(row, "base_rate", Tracked.unknown("SAMPLE"))  # noqa: B010
    setattr(row, "fringe", Tracked.unknown("SAMPLE"))  # noqa: B010
    setattr(row, "burden_pct", Tracked(Decimal(2), Marker.NONE))  # noqa: B010
    with pytest.raises(IntegrityError), transaction.atomic():
        row.save()


def test_service_values_from_the_product3_lists() -> None:
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    _unit(admin, "SAMPLE-A")
    for row in [
        ("SAMPLE Dip", "None", "EA", "10"),
        ("Passivation", "SAMPLE X-ray", "EA", "10"),
        ("Passivation", "None", "SAMPLE", "10"),
    ]:
        assert client.post(f"{SERVICE}new/", _service([row])).status_code == 400
    good = _service(
        [
            ("Oxygen Clean", "Cryogenic/Coldshock", "EA", "240.50"),
            ("Welding", "Hydrostatic", "LF", ""),
        ],
        unit="SAMPLE-A",
    )
    assert client.post(f"{SERVICE}new/", good).status_code == 302
    rows = _by_key(rc.rates_in_effect("SAMPLE-A", D2, "ServiceProcess"))
    oxygen = rows["Oxygen Clean | Cryogenic/Coldshock"]
    assert (oxygen.unit, oxygen.base_rate.value) == ("EA", Decimal("240.5"))
    assert oxygen.fringe.marker is Marker.NOT_APPLICABLE
    assert rows["Welding | Hydrostatic"].base_rate.marker is Marker.UNKNOWN
    # Equipment (4D.6) is not built: refused.
    with pytest.raises(SettingRefused):
        rc.save_card(admin, "Equipment", None, "SAMPLE", D1, None, [], "SAMPLE")
    assert client.get("/administration/company/rate-cards/equipment/").status_code == 404


def test_business_unit_is_a_foreign_key_from_the_choices() -> None:
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    _unit(admin, "SAMPLE-A")
    field = RateCard._meta.get_field("unit")
    assert field.related_model is BusinessUnit
    page = client.get(f"{LABOR}new/").content.decode()
    for code, label in cs.business_unit_choices():
        assert f'value="{code}"' in page and label in page
    response = client.post(
        f"{LABOR}new/", _labor([("SAMPLE Fitter", "1", "1", "1")], unit="SAMPLE-Z")
    )
    assert response.status_code == 400
    with pytest.raises(IntegrityError), transaction.atomic():
        RateCard.objects.create(
            unit_id="SAMPLE-Z",
            kind="Labor",
            name="SAMPLE",
            effective_from=D1,
            reason="SAMPLE",
            changed_by="1",
        )
        connection.check_constraints()


def test_changes_logged_administrators_only_never_edited() -> None:
    admin, client = _signed_in("admin", Role.ADMINISTRATOR)
    _, user_client = _signed_in("estimator")
    assert user_client.get(LABOR).status_code == 403
    assert (
        user_client.post(f"{LABOR}new/", _labor([("SAMPLE Fitter", "1", "1", "1")])).status_code
        == 403
    )
    assert Client().get(LABOR).status_code == 302  # signed out: sign-in page
    no_reason = _labor([("SAMPLE Fitter", "1", "1", "1")], reason="")
    assert client.post(f"{LABOR}new/", no_reason).status_code == 400
    assert (
        client.post(f"{LABOR}new/", _labor([("SAMPLE Fitter", "1", "1", "1")])).status_code == 302
    )
    card = RateCard.objects.get()
    rows = ChangeLog.objects.filter(record__startswith="rate line")
    assert rows.exists() and {r.person for r in rows} == {str(admin.pk)}
    assert {r.reason for r in rows} == {"SAMPLE rates"}
    assert AuditEvent.objects.filter(
        kind=AuditKind.ADMIN_ACTION, detail__card_id=card.card_id
    ).exists()
    card.name = "SAMPLE renamed"
    with pytest.raises(CompanySettingChangeRefused):
        card.save()
    with pytest.raises(CompanySettingChangeRefused):
        RateCard.objects.get().delete()
    with pytest.raises(CompanySettingChangeRefused):
        RateCardLine.objects.get().save()
    card = RateCard.objects.get()
    card.effective_to = D3  # set once, as when the next version closes it
    card.save()
    card.effective_to = date(2027, 6, 1)
    with pytest.raises(CompanySettingChangeRefused):
        card.save()
