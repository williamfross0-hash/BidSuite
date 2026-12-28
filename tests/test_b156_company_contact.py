"""B156 (BS-085): the company's address, telephone and e-mail are entered once and printed on the
proposal letter and the forms; a joint venture's stay blank (design 4D.6, 7.10). SAMPLE data."""

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b153_proposal_letter import _ctx, _ready

from app.core import licences
from app.core.companysettings import SettingRefused
from app.estimating import proposalletter
from app.estimating.contracts import BidRole
from app.forms.mapper import SOURCES

pytestmark = pytest.mark.django_db
PAGE = "/administration/company/registration/"
CONTACT = {"street": "1 SAMPLE Way", "city": "SAMPLE City", "state": "FL", "zip_code": "00000",
           "phone": "555-0100", "email": "bids@sample.invalid"}  # fmt: skip


@pytest.fixture(autouse=True)
def files_root(settings: Any, tmp_path: Path) -> None:
    settings.BIDSUITE_FILES_ROOT = tmp_path


def test_b156_entered_once_and_printed_everywhere(team: Team) -> None:
    bid = _ready(team, "SAMPLE-B156-1")
    assert "SAMPLE Way" not in proposalletter.letter_html(_ctx(bid, team))
    assert SOURCES["Company address"](bid) is None  # Unknown stays blank
    admin = _client(team.admin, team.admin_secret)
    post = {"unit": bid.business_unit_id, "effective_from": "2026-02-01", "uei": "", "cage": "",
            "legal_name": "SAMPLE Mechanical LLC", "sam_expires": "", "last_checked": "",
            "reason": "SAMPLE", **CONTACT}  # fmt: skip
    assert admin.post(PAGE, post).status_code == 302
    page = admin.get(f"{PAGE}?unit={bid.business_unit_id}").content.decode()
    assert 'value="1 SAMPLE Way"' in page  # the next version starts from the current values
    html = proposalletter.letter_html(_ctx(bid, team))
    for text in ("1 SAMPLE Way", "SAMPLE City, FL 00000", "555-0100 · bids@sample.invalid"):
        assert text in html
    both = SOURCES["Company name and address"](bid)
    assert both is not None
    assert both.value == "SAMPLE Mechanical LLC\n1 SAMPLE Way\nSAMPLE City, FL 00000"
    bid.role = BidRole.JV.value
    assert SOURCES["Company telephone"](bid) is None and SOURCES["Company address"](bid) is None


def test_b156_a_wrong_email_is_refused(team: Team) -> None:
    bid = _ready(team, "SAMPLE-B156-2")
    with pytest.raises(SettingRefused, match="E-mail"):
        licences.save_registration(
            team.admin, bid.business_unit_id, date(2026, 2, 1), "SAMPLE", "", "", "", "", "SAMPLE",
            {"email": "bids"},
        )  # fmt: skip
