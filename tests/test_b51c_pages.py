"""Block B51c: state, local and commercial requirement pages (design 7.4h, 11.2a). SAMPLE data
only. Each record is saved and refused through its page: the bid team saves; outsiders and
Administrators get 403 (pages._open_bid); signed-out visitors go to the sign-in page.
AT-ST1 and AT-ST3 are in tests/test_b51a_state_local.py, AT-ST2 in test_b51b_participation.py.
"""

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b19a_grids import _file
from test_b31a_forms import _federal
from test_b51a_state_local import _state_bid, _state_decision, team  # noqa: F401 (fixture)
from test_b57d_entry_pages import _errors
from test_b58a_regulatory import _baseline, _verify

from app.core.models import LibraryEntry, LibraryFolder, LibraryVersion
from app.estimating import regulatory, statelocal
from app.estimating.contracts import BidType
from app.estimating.models import (
    Bid,
    ContractTerm,
    GoodFaithEffort,
    ParticipationFirm,
    ParticipationGoal,
    Risk,
    StateCertification,
    TaxTreatment,
    WageDecision,
)
from app.forms.models import MappedForm

pytestmark = pytest.mark.django_db
SHA = "0" * 64  # pragma: allowlist secret (SAMPLE placeholder hash, not a key)


def _url(name: str, bid: Bid) -> str:
    return reverse(name, args=[bid.bid_id])


def _refused_to_others(people: Team, url: str, post: dict[str, str]) -> None:
    """Outsiders and Administrators get 403; signed-out visitors go to the sign-in page."""
    for user, secret in (
        (people.outsider, people.outsider_secret),
        (people.admin, people.admin_secret),
    ):
        other = _client(user, secret)
        assert other.get(url).status_code == 403
        assert other.post(url, post).status_code == 403
    for response in (Client().get(url), Client().post(url, post)):
        assert response.status_code == 302 and "/accounts/login/" in response["Location"]


def _mapped_form(people: Team) -> MappedForm:
    entry = LibraryEntry.objects.create(folder=LibraryFolder.STATE_FORMS, name="SAMPLE ST-1.pdf")
    version = LibraryVersion.objects.create(entry=entry, version=1, sha256=SHA, size=1,
                                            path="SAMPLE/ST-1.pdf")  # fmt: skip
    return MappedForm.objects.create(
        form_id="MF-0901", form_no="SAMPLE ST-1", title="SAMPLE state affidavit",
        library_version=version, sha256=SHA, created_by=people.admin, published_by=people.admin,
        published_at=timezone.now(),
    )  # fmt: skip


def test_b51c_contract_terms_page(team: Team) -> None:  # noqa: F811
    bid = _state_bid(team, "SAMPLE-B51C-001")
    assert ContractTerm.objects.filter(bid=bid).count() == 10  # seeded at bid start
    url = _url("bid_contract_terms", bid)
    est = _client(team.estimator, team.estimator_secret)
    page = est.get(url).content.decode()
    assert "liquidated damages" in page and "Save the answer" in page
    assert 'id="hold-reasons"' not in page and 'id="not-applicable"' not in page

    uncited = est.post(url, {"seq": "2", "answer": "SAMPLE: mutual", "material": "N"})
    assert uncited.status_code == 400 and "citation" in _errors(uncited.content.decode())
    assert est.post(url, {"seq": "", "material": "Y"}).status_code == 400

    held = est.post(url, {"seq": "1", "material": "Y"})  # material, answer Unknown
    assert held.status_code == 302
    page = est.get(url).content.decode()
    assert 'id="hold-reasons"' in page and "CT-01" in page and "Yes, material" in page
    assert Risk.objects.filter(bid=bid, risk_id="CT-01").exists()
    assert statelocal.unanswered_material(bid)

    saved = est.post(url, {"seq": "1", "material": "Y", "answer": "SAMPLE: 500 per day",
                           "citation": "SAMPLE § 00 72 00 art. 9"})  # fmt: skip
    assert saved.status_code == 302 and statelocal.unanswered_material(bid) == []
    assert "SAMPLE § 00 72 00 art. 9" in est.get(url).content.decode()
    _refused_to_others(team, url, {"seq": "3", "material": "Y"})
    assert ContractTerm.objects.get(bid=bid, seq=3).material == "Unknown"

    # The bid page links it; a Federal bid has it in "Not applicable to this bid".
    bid_page = est.get(reverse("bid_page", args=[bid.bid_id])).content.decode()
    assert _url("bid_contract_terms", bid) in bid_page
    assert _url("bid_state_requirements", bid) in bid_page
    federal = _federal(team, "SAMPLE-B51C-002")
    assert not ContractTerm.objects.filter(bid=federal).exists()
    fed_url = _url("bid_contract_terms", federal)
    page = est.get(fed_url).content.decode()
    assert 'id="not-applicable"' in page and "Not applicable to this bid (1)" in page
    refused = est.post(fed_url, {"action": "seed"})
    assert (
        refused.status_code == 400 and "State and local and Commercial" in refused.content.decode()
    )
    assert (
        'id="state-not-applicable"'
        in est.get(reverse("bid_page", args=[federal.bid_id])).content.decode()
    )
    assert BidType(_bid(team, "SAMPLE-B51C-003").bid_type) is BidType.COMMERCIAL
    assert ContractTerm.objects.filter(bid__bid_no="SAMPLE-B51C-003").count() == 10


def test_b51c_state_requirements_page(team: Team) -> None:  # noqa: F811
    bid = _state_bid(team, "SAMPLE-B51C-010")
    url = _url("bid_state_requirements", bid)
    est = _client(team.estimator, team.estimator_secret)
    form = _mapped_form(team)
    signed = _file(bid, "SAMPLE signed affidavit.pdf", team.estimator)
    cert_file = _file(bid, "SAMPLE DBE certificate.pdf", team.estimator)
    page = est.get(url).content.decode()
    assert "No state certification recorded" in page and "SAMPLE state affidavit" in page
    assert "<strong>Met</strong>" in page

    bad = est.post(url, {"cert_type": "", "form_id": "MF-9999"})
    assert bad.status_code == 400 and "published form-mapper form" in _errors(bad.content.decode())
    assert est.post(url, {"cert_type": "SAMPLE E-Verify", "form_id": form.form_id,
                          "statute_citation": "SAMPLE Stat. § 1"}).status_code == 302  # fmt: skip
    cert = StateCertification.objects.get(bid=bid)
    assert cert.form_id == form.form_id and cert.signer == ""
    page = est.get(url).content.decode()
    assert "Not signed yet" in page and "is not signed" in page and "Not met" in page
    assert est.post(url, {"record_id": str(cert.pk), "cert_type": "SAMPLE E-Verify",
                          "form_id": form.form_id, "signer": "SAMPLE Signer",
                          "evidence_id": str(signed.pk)}).status_code == 302  # fmt: skip
    assert "Signed by SAMPLE Signer" in est.get(url).content.decode()

    refused = est.post(url, {"action": "goal", "program": "", "goal": "abc"})
    assert refused.status_code == 400
    added = est.post(url, {"action": "goal", "program": "DBE", "goal": "10000",
                           "goal_source": "SAMPLE ITB", "goal_text": "SAMPLE 10%"})  # fmt: skip
    assert added.status_code == 302
    goal = ParticipationGoal.objects.get(bid=bid)
    no_file = est.post(url, {"action": "firm", "goal_id": str(goal.pk), "firm_name": "SAMPLE A",
                             "committed": "6000"})  # fmt: skip
    assert no_file.status_code == 400 and not ParticipationFirm.objects.exists()
    assert est.post(url, {"action": "firm", "goal_id": str(goal.pk), "firm_name": "SAMPLE A",
                          "committed": "6000", "committed_source": "SAMPLE letter",
                          "evidence_id": str(cert_file.pk)}).status_code == 302  # fmt: skip
    page = est.get(url).content.decode()
    assert "below the goal" in page and "Not met" in page

    no_desc = est.post(url, {"action": "effort", "goal_id": str(goal.pk),
                             "evidence_id": str(cert_file.pk)})  # fmt: skip
    assert no_desc.status_code == 400 and not GoodFaithEffort.objects.exists()
    log = _file(bid, "SAMPLE outreach log.pdf", team.estimator)
    effort = est.post(url, {"action": "effort", "goal_id": str(goal.pk),
                            "description": "SAMPLE outreach",
                            "evidence_id": str(log.pk)})  # fmt: skip
    assert effort.status_code == 302
    page = est.get(url).content.decode()
    assert "Good-faith efforts: SAMPLE outreach" in page and "<strong>Met</strong>" in page
    _refused_to_others(team, url, {"action": "goal", "program": "MBE", "goal": "1"})
    assert ParticipationGoal.objects.filter(bid=bid).count() == 1


def test_b51c_tax_treatment_and_wage_authority(team: Team) -> None:  # noqa: F811
    bid = _state_bid(team, "SAMPLE-B51C-020")
    est = _client(team.estimator, team.estimator_secret)
    url = _url("bid_pricing_inputs", bid)
    assert "Recorded: <strong>Unknown</strong>" in est.get(url).content.decode()
    exempt = est.post(url, {"action": "tax", "treatment": "Exempt with certificate"})
    assert exempt.status_code == 400 and "never assumed" in _errors(exempt.content.decode())
    cert = _file(bid, "SAMPLE exemption certificate.pdf", team.estimator)
    assert est.post(url, {"action": "tax", "treatment": "Exempt with certificate",
                          "certificate_id": str(cert.pk)}).status_code == 302  # fmt: skip
    assert TaxTreatment.objects.get(bid=bid).treatment == "Exempt with certificate"
    _refused_to_others(team, url, {"action": "tax", "treatment": "Taxable"})
    assert TaxTreatment.objects.get(bid=bid).treatment == "Exempt with certificate"

    wages = _url("bid_wage_decisions", bid)
    bad = est.post(wages, {"identifier": "SAMPLE-ST-0002", "modification_no": "0",
                           "locality": "SAMPLE", "construction_type": "Building",
                           "issuing_authority": "County"})  # fmt: skip
    assert bad.status_code == 400 and "issuing authority" in _errors(bad.content.decode())
    saved = est.post(wages, {"identifier": "SAMPLE-ST-0002", "modification_no": "0",
                             "locality": "SAMPLE", "construction_type": "Building",
                             "issuing_authority": "Local",
                             "authority_ref": "SAMPLE City determination 7"})  # fmt: skip
    d = WageDecision.objects.get(bid=bid, identifier="SAMPLE-ST-0002")
    assert saved.status_code == 302 and (d.issuing_authority, d.authority_ref) == (
        "Local", "SAMPLE City determination 7")  # fmt: skip
    _refused_to_others(team, wages, {"identifier": "SAMPLE-ST-9"})

    governing = _state_decision(bid, team)
    page_url = reverse("bid_wage_decision", args=[bid.bid_id, governing.wd_id])
    page = est.get(page_url).content.decode()
    assert "Issued by State" in page and "Not verified:" in page
    assert est.post(page_url, {"action": "applicability"}).status_code == 400
    _baseline(bid, team)
    check = regulatory.add_check(bid, "WageDecision", "SAMPLE state act § 1", by=team.lead,
                                 material="Y")  # fmt: skip
    linked = est.post(page_url, {"action": "applicability", "applicability_check": str(check.pk)})
    assert linked.status_code == 302
    governing.refresh_from_db()
    assert governing.applicability_check_id == check.pk
    _verify(check, team, applies="Yes", verified_value="SAMPLE: applies")
    assert "Applies: checked" in est.get(page_url).content.decode()
    _refused_to_others(team, page_url, {"action": "applicability"})
