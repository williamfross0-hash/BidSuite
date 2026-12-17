"""B101: the Company records page and citing past performance on a bid (design 7.14, 7.9b A5).

Before B101 past performance and company credentials were services only. SAMPLE data only.
"""

from decimal import Decimal

import pytest
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b61a_qualifications import _prequal

from app.estimating import companyrecords, pastperformance
from app.estimating.models import PackageItem
from app.rules.contracts import Marker

pytestmark = pytest.mark.django_db


def test_company_records_page_adds_and_replaces(team: Team) -> None:  # noqa: F811
    url = reverse("company_records")
    assert _client(team.estimator, team.estimator_secret).get(url).status_code == 403
    admin = _client(team.admin, team.admin_secret)
    page = admin.get(url).content.decode()
    assert 'id="no-records"' in page and 'id="no-credentials"' in page
    assert url in admin.get(reverse("administration")).content.decode()
    added = admin.post(url, {"kind_of_record": "past_performance", "customer": "SAMPLE Agency",
                             "contract_number": "SAMPLE-C-101", "value": "",
                             "rating": "SAMPLE Very Good", "rating_evidence": "SAMPLE-CPARS.pdf",
                             "tags": "HVAC, Federal"})  # fmt: skip
    assert added.status_code == 302
    (first,) = pastperformance.records()
    assert getattr(first, "value").marker is Marker.UNKNOWN  # noqa: B009 (blank is never zero)
    assert first.relevance_tags == ["Federal", "HVAC"]
    refused = admin.post(url, {"kind_of_record": "past_performance", "customer": "SAMPLE",
                               "contract_number": "SAMPLE-1", "rating": "SAMPLE Good"})  # fmt: skip
    assert refused.status_code == 400 and "evidence" in refused.content.decode()
    admin.post(url, {"kind_of_record": "past_performance", "customer": "SAMPLE Agency",
                     "contract_number": "SAMPLE-C-101", "value": "1,250,000",
                     "replaces": str(first.record_id)})  # fmt: skip
    (second,) = pastperformance.records()
    assert second.record_id != first.record_id
    assert getattr(second, "value").value == Decimal("1250000")  # noqa: B009
    assert admin.post(url, {"kind_of_record": "credential", "kind": "Surety letter",
                            "issuer": "SAMPLE Surety", "issued": "2026-01-05",
                            "expires": "2026-12-31"}).status_code == 302  # fmt: skip
    (credential,) = companyrecords.credentials()
    assert credential.issuer == "SAMPLE Surety"
    bad_date = admin.post(url, {"kind_of_record": "credential", "kind": "Other",
                                "issued": "05/01/2026"})  # fmt: skip
    assert bad_date.status_code == 400 and "enter a date" in bad_date.content.decode()


def test_bid_team_cites_a_record(team: Team) -> None:  # noqa: F811
    record = pastperformance.record(team.manager, customer="SAMPLE Agency",
                                    contract_number="SAMPLE-C-102")  # fmt: skip
    bid = _prequal(team, "SAMPLE-B101-1")
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("bid_past_performance", args=[bid.bid_id])
    assert url in client.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert "SAMPLE-C-102" in client.get(url).content.decode()
    assert client.post(url, {"record_id": str(record.record_id)}).status_code == 302
    page = client.get(url).content.decode()
    assert 'id="cited"' in page and 'id="none-left"' in page
    assert PackageItem.objects.filter(bid=bid, pkg_item_id="PP-001").exists()
    again = client.post(url, {"record_id": str(record.record_id)})
    assert again.status_code == 400 and "already cited" in again.content.decode()
