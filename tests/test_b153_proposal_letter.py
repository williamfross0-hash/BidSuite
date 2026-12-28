"""B153: the proposal letter (bsbugs BS-082) and the bid price on mapped customer forms
(BS-083); design 7.9, 7.10, 7.4f F-6, 4C. SAMPLE data only."""

from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from pypdf import PdfReader
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b24_reconcile import _t
from test_b30c_est_tasks import _approve_price
from test_b136_pricing import _priced
from test_b141_owner_decisions import _bid_lines, _name, _terms

from app.estimating import outputs, proposalletter
from app.estimating.models import Bid, BidPrime, Exclusion, Qualification
from app.estimating.release import latest_version
from app.forms.mapper import SOURCES
from app.rules.contracts import Marker
from app.rules.tracked import Tracked

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def files_root(settings: Any, tmp_path: Path) -> None:
    settings.BIDSUITE_FILES_ROOT = tmp_path


def _ctx(bid: Bid, team: Team) -> outputs.Context:
    version = latest_version(bid)
    assert version is not None
    return outputs.Context(bid, version, team.estimator, bid.created_at, "")


def _qualify(bid: Bid, team: Team, qual_id: str, text: str, **more: Any) -> None:
    more.setdefault("kind", "Clarification")
    version = latest_version(bid)
    assert version is not None
    Qualification.objects.create(bid=bid, version=version, qual_id=qual_id, text=text,
                                 created_by=team.estimator, **more)  # fmt: skip


def _exclude(bid: Bid, team: Team, key: str, text: str, **more: Any) -> None:
    Exclusion.objects.create(bid=bid, exclusion_id=key, description=text,
                             reason="SAMPLE internal reason", owner="SAMPLE owner",
                             created_by=team.estimator, **more)  # fmt: skip


def _ready(team: Team, no: str) -> Bid:
    bid = _priced(team, no)
    _name(team, bid)
    _bid_lines(bid, team)
    return bid


def test_b153_the_letter_carries_price_terms_and_no_internal_reason(team: Team) -> None:
    bid = _ready(team, "SAMPLE-B153-1")
    _qualify(bid, team, "Q-1", "SAMPLE work in normal hours")
    _qualify(bid, team, "Q-2", "SAMPLE note kept inside", disclosed=False)
    _exclude(bid, team, "X-1", "SAMPLE asbestos removal")
    _exclude(bid, team, "X-2", "SAMPLE not told", disclosed_in_package=False)
    draft = proposalletter.letter_html(_ctx(bid, team))
    assert "DRAFT, do not submit" in draft and "price is not approved" in draft
    assert "how long the price holds is not confirmed" in draft
    _terms(bid, team, bid_validity_days=_t("60"))
    _approve_price(bid, team)
    html = proposalletter.letter_html(_ctx(bid, team))
    assert "DRAFT" not in html and "60 calendar days" in html
    assert "SAMPLE Mechanical LLC" in html and "$1,234.50" in html and bid.owner_agency in html
    assert "SAMPLE work in normal hours" in html and "SAMPLE asbestos removal" in html
    for kept_inside in ("SAMPLE note kept inside", "SAMPLE not told", "internal reason", "Q-1"):
        assert kept_inside not in html
    made = _client(team.estimator, team.estimator_secret).post(
        f"/bids/{bid.bid_id}/outputs/", {"kind": proposalletter.KIND}
    )
    assert made.status_code == 200
    row = outputs.outputs_for(bid)[0]
    assert row.kind == proposalletter.KIND and row.file.name.startswith("Proposal_Letter_")
    text = PdfReader(BytesIO(proposalletter.letter(_ctx(bid, team)))).pages[0].extract_text()
    assert "Signature" in text


def test_b153_one_prime_never_sees_another(team: Team) -> None:
    bid = _ready(team, "SAMPLE-B153-2")
    one = BidPrime.objects.create(bid=bid, prime_name="SAMPLE Prime One", scope_offered="SAMPLE",
                                  created_by=team.estimator)  # fmt: skip
    assert "SAMPLE Prime One" in proposalletter.letter_html(_ctx(bid, team))
    BidPrime.objects.create(bid=bid, prime_name="SAMPLE Prime Two", scope_offered="SAMPLE",
                            created_by=team.estimator)  # fmt: skip
    html = proposalletter.letter_html(_ctx(bid, team))
    assert "SAMPLE Prime" not in html and "_____" in html
    _qualify(bid, team, "Q-1", "SAMPLE for one prime", bid_prime=one)
    with pytest.raises(outputs.OutputRefused, match="one prime only"):
        proposalletter.letter_html(_ctx(bid, team))


def test_b153_a_mapped_form_takes_the_price_only_once_approved(team: Team) -> None:
    bid = _ready(team, "SAMPLE-B153-3")
    price = SOURCES["Bid price: total of the base lines"]
    percent = SOURCES["Bid guarantee: percent of the bid"]
    assert price(bid) is None and percent(bid) is None
    _terms(bid, team, penal_pct=_t("0.05"), penal_sum=_t("61.73"))
    _approve_price(bid, team)
    found, held = price(bid), percent(bid)
    assert found is not None and found.value == "$1,234.50"  # the option line is not in it
    assert held is not None and held.value == "5%"
    amount = SOURCES["Bid guarantee: amount"](bid)
    assert amount is not None and amount.value == "$61.73"
    customer = SOURCES["Customer (owner or agency)"](bid)
    assert customer is not None and customer.value == bid.owner_agency


def test_b153_an_unconfirmed_guarantee_stays_blank(team: Team) -> None:
    bid = _ready(team, "SAMPLE-B153-4")
    unsure = Tracked(Decimal("0.05"), Marker.NOT_VERIFIED, reason="SAMPLE")
    _terms(bid, team, penal_pct=unsure)
    assert SOURCES["Bid guarantee: percent of the bid"](bid) is None


def test_b154_a_mapped_form_can_be_removed_from_use(team: Team) -> None:
    """A SAMPLE test form goes once the real one is mapped; what was filled is kept."""
    from datetime import UTC, datetime

    from app.core.models import LibraryEntry, LibraryVersion
    from app.forms import mapper
    from app.forms.contracts import FormRefused
    from app.forms.models import FormChangeRefused, MappedForm

    entry = LibraryEntry.objects.create(folder=mapper.FOLDER, name="SAMPLE-T01.pdf")
    version = LibraryVersion.objects.create(
        entry=entry, version=1, sha256="a" * 64, path="SAMPLE", size=1, published_by="SAMPLE"
    )
    form = MappedForm.objects.create(form_id="MF-0001", form_no="SAMPLE-T01", title="SAMPLE",
                                     library_version=version, sha256="a" * 64, fields=[],
                                     created_by=team.admin, published_by=team.admin,
                                     published_at=datetime.now(UTC))  # fmt: skip
    assert mapper.published() == [form]
    with pytest.raises(FormRefused, match="only Administrators"):
        mapper.remove(form, team.estimator)
    page = _client(team.admin, team.admin_secret).post(
        "/administration/forms/mapper/MF-0001/", {"action": "remove"}
    )
    assert page.status_code == 200 and "Removed from use" in page.content.decode()
    form.refresh_from_db()
    assert form.removed_by == team.admin and mapper.published() == []
    bid = _ready(team, "SAMPLE-B154-1")
    with pytest.raises(FormRefused, match="removed from use"):
        mapper.fill_mapped(bid, "MF-0001", by=team.estimator)
    with pytest.raises(FormRefused, match="already removed"):
        mapper.remove(form, team.admin)
    form.title = "changed"
    with pytest.raises(FormChangeRefused):
        form.save()
    with pytest.raises(FormChangeRefused):
        form.delete()
