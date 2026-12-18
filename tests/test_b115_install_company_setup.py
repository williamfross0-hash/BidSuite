"""B115: the installer asks the work types and business units (design 1A, 4B; issue 7 from
the v1.0.0 test). B114: migration and seed output goes to the setup log (issue 6).
All units, names and accounts are SAMPLE values invented for these tests."""

import importlib.util
import io
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from app.core import companysettings as cs
from app.core.contracts import Role
from app.core.management.commands.company_setup import parse_units
from app.core.models import AccountKind, AuditEvent, User, WorkType

REPO = Path(__file__).resolve().parents[1]
INSTALL = (REPO / "installer" / "install.sh").read_text(encoding="utf-8")
_spec = importlib.util.spec_from_file_location("b115_answers", REPO / "installer" / "answers.py")
assert _spec is not None and _spec.loader is not None
answers: Any = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(answers)

UNITS = "SBU | SAMPLE Building Unit | SAMPLE Town | PB ; SQS | SAMPLE Quote Shop"


def test_b115_answers_check_the_units_and_default_both_work_types() -> None:
    units, problems = answers.business_units(UNITS)
    assert problems == []
    assert units == [
        ("SBU", "SAMPLE Building Unit", "SAMPLE Town", "PB"),
        ("SQS", "SAMPLE Quote Shop", "", "SVC"),
    ]
    assert [u[:2] for u in parse_units(UNITS)] == [u[:2] for u in units]  # same reading
    bad = answers.business_units("sbu | x ; SBU | ; A | B | C | D | E ; P | Q | R | bad-")[1]
    assert any("sbu" in p and "capital" in p for p in bad)
    assert any("SBU: enter its name" in p for p in bad)
    assert any("CODE | Name" in p for p in bad)
    assert any("prefix" in p for p in bad)
    assert answers.business_units("A | One; A | Two")[1] == ["business unit A is listed twice"]
    assert answers.WORK_TYPES == ("both", "construction", "service")
    assert "work_types" in answers.KEYS and "business_units" in answers.KEYS


def _admin() -> User:
    return User.objects.create_user(
        username="sample-b115-admin",
        role=Role.ADMINISTRATOR.value,
        account_kind=AccountKind.LOCAL,
    )


@pytest.mark.django_db
def test_b115_company_setup_applies_the_answers_once() -> None:
    _admin()
    out = io.StringIO()
    call_command(
        "company_setup", "--as", "sample-b115-admin", "--work-types", "construction",
        "--units", UNITS, stdout=out,
    )  # fmt: skip
    assert cs.work_type_enabled(WorkType.CONSTRUCTION)
    assert not cs.work_type_enabled(WorkType.SERVICE)
    unit = cs.require_business_unit("SBU")
    assert (unit.name, unit.location, unit.item_id_prefix) == (
        "SAMPLE Building Unit",
        "SAMPLE Town",
        "PB",
    )
    assert cs.require_business_unit("SQS").item_id_prefix == "SVC"
    assert unit.reason.startswith("set at install")
    assert AuditEvent.objects.filter(detail__action="work type switched").exists()
    again = io.StringIO()
    call_command(
        "company_setup", "--as", "sample-b115-admin", "--work-types", "construction",
        "--units", UNITS, stdout=again,
    )  # fmt: skip
    assert "Kept the existing business unit SBU" in again.getvalue()
    assert len(cs.unit_history("SBU")) == 1


@pytest.mark.django_db
def test_b115_company_setup_needs_an_administrator() -> None:
    User.objects.create_user(username="sample-b115-user", role=Role.USER.value)
    with pytest.raises(CommandError, match="not an active Administrator"):
        call_command("company_setup", "--as", "sample-b115-user", stdout=io.StringIO())


def test_b115_installer_runs_company_setup_after_the_accounts() -> None:
    start = INSTALL.split("start_and_seed() {", 1)[1].split("\n}\n", 1)[0]
    assert start.index('company_setup "$mode" "$profile"') > start.index("break-glass")
    assert start.index('company_setup "$mode" "$profile"') < start.index("write_install_log")
    setup = INSTALL.split("company_setup() {", 1)[1].split("\n}\n", 1)[0]
    assert "manage company_setup --as" in setup and "--work-types" in setup
    update = INSTALL.split("update_start() {", 1)[1].split("\n}\n", 1)[0]
    assert "company_setup" not in update  # an update keeps the company's own settings


def test_b114_setup_output_goes_to_the_setup_log() -> None:
    assert 'readonly SETUP_LOG="$LOG_DIR/setup.log"' in INSTALL
    seed = INSTALL.split("seed_library() {", 1)[1].split("\n}\n", 1)[0]
    assert "quietly manage seed_library" in seed and "quietly manage seed_forms" in seed
    quiet = INSTALL.split("quietly() {", 1)[1].split("\n}\n", 1)[0]
    assert 'tee -a "$SETUP_LOG"' in quiet and "grep -v '^{'" in quiet
    migrate = INSTALL.split("migrate_db() {", 1)[1].split("\n}\n", 1)[0]
    assert "migrate --noinput" in migrate and "database changes applied" in migrate
