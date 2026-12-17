"""B47: platform acceptance tests AT-I1 to AT-I4 and AT-W1 to AT-W4 (design 11.3, 4.2).

Done when (12.4 row B47): AT-I1 to AT-I4 and AT-W1 to AT-W4 pass on Ubuntu 26.04 and 24.04.
B47a ran them on 26.04; B47b1 adds 24.04 (install.sh takes Sigstore's cosign package there,
pinned by SHA-256). AT-I3 stays open (no offline bundle); see PLATFORM.

- PLATFORM maps each test ID to the named tests that carry it, the hosts they run on and
  what is still missing. test_platform_map_is_complete keeps it true: every mapped test
  exists, and every test_at_i*/test_at_w* in tests/ is mapped.
- AT-W1 to AT-W4 also run on an installed stack: tests/b47_installed_atw.py is run in the
  installed web container by test_at_i1_one_command_install (barebones ubuntu:26.04 and,
  since B47b1, ubuntu:24.04). The
  same checks run here on the test database (SQLite, SAMPLE clamd), so a change that breaks
  them is seen in seconds rather than after an install.
- Container hosts are the official ubuntu:26.04 and ubuntu:24.04 images on the CI runner's
  architecture (amd64). arm64 and a real minimized Ubuntu Server VM: Not verified.
- 11.6 Backup targets (recovery point 24 h, recovery time 8 h, quarterly AT-I4 restore) and
  Performance (p95 under 2 s for grids up to 5,000 lines, 200-row import under 60 s) are
  accepted defaults (Appendix B PD-01, PD-02): targets, Not verified as facts; AT-I4 times
  nothing. 11.6 Accessibility is AT-UI's (B83c); nothing here checks it.
SAMPLE data only.
"""

import ast
from pathlib import Path

import b47_installed_atw as atw
import pytest
import test_b13a_upload as b13a
from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import models
from django.db.models.functions import Length
from pytest_django.fixtures import Settings as SettingsWrapper

from app.core.contracts import Role
from app.core.library import publish_version

TESTS = Path(__file__).resolve().parent
clamd = b13a.clamd  # SAMPLE clamd: FOUND for the anti-virus test file, else OK

APP = "app (CI runner, test database)"
HOST_2604 = "barebones ubuntu:26.04 container"
INSTALLED_2604 = "installed stack on barebones ubuntu:26.04 (AT-I1 run)"
HOST_2404 = "barebones ubuntu:24.04 container"  # B47b1
INSTALLED_2404 = "installed stack on barebones ubuntu:24.04 (AT-I1 run)"  # B47b1
BOTH = f"{HOST_2604} and {HOST_2404}"
INSTALLED_BOTH = f"{INSTALLED_2604} and {INSTALLED_2404}"
# test ID -> ((module, named test, where it runs), ...), what is missing ("" = nothing)
PLATFORM: dict[str, tuple[tuple[tuple[str, str, str], ...], str]] = {
    "AT-I1": (
        (("test_b05b_start", "test_at_i1_one_command_install", BOTH),),
        "",
    ),
    "AT-I2": (
        (
            ("test_b03_release", "test_at_i2_end_of_life_refusal", APP),
            ("test_b04_install", "test_expired_component_stops_install", HOST_2604),
            ("test_b04_install", "test_expired_component_stops_install_2404", HOST_2404),
            ("test_b06b_update", "test_at_i2_update_refuses_end_of_life", HOST_2604),
        ),
        "update refusal on 24.04 not run: update mode checks the release (step 3) before any "
        "package step, with the same script on both releases (B47b1 TODO(design))",
    ),
    "AT-I3": (
        (("test_b47_platform", "test_at_i3_offline_bundle", "nowhere (skipped)"),),
        "26.04 and 24.04: blocked. No 12.4 row builds the offline bundle "
        "(bidsuite-offline-<version>.run, 4.2, 4.5): TODO(design)",
    ),
    "AT-I4": (
        (
            (
                "test_b06_backup",
                "test_at_i4_backup_and_restore",
                f"two {HOST_2604}s, two {HOST_2404}s",
            ),
        ),
        "",
    ),
    "AT-W1": (
        (
            ("test_b10_accounts", "test_at_w1_role_separation", APP),
            ("test_b05b_start", "test_at_i1_one_command_install", INSTALLED_BOTH),
        ),
        "",
    ),
    "AT-W2": (
        (
            ("test_b13b_downloads", "test_at_w2_download_control", APP),
            ("test_b05b_start", "test_at_i1_one_command_install", INSTALLED_BOTH),
        ),
        "",
    ),
    "AT-W3": (
        (
            ("test_b14_library", "test_at_w3_template_copy", APP),
            ("test_b05b_start", "test_at_i1_one_command_install", INSTALLED_BOTH),
        ),
        "",
    ),
    "AT-W4": (
        (
            ("test_b13a_upload", "test_at_w4_upload_scan", APP),
            ("test_b13a_upload", "test_at_w4_real_clamav", "clamav/clamav:stable container"),
            ("test_b05b_start", "test_at_i1_one_command_install", INSTALLED_BOTH),
        ),
        "",
    ),
}
PLATFORM_IDS = tuple(f"AT-I{n}" for n in range(1, 5)) + tuple(f"AT-W{n}" for n in range(1, 5))


def _test_names(module: str) -> set[str]:
    tree = ast.parse((TESTS / f"{module}.py").read_text(encoding="utf-8"))
    return {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}


def test_platform_map_is_complete() -> None:
    assert tuple(PLATFORM) == PLATFORM_IDS
    mapped = set()
    for runs, _missing in PLATFORM.values():
        for module, name, _where in runs:
            assert name in _test_names(module), f"{module}.{name} does not exist"
            mapped.add((module, name))
    named = {
        (path.stem, name)
        for path in TESTS.glob("test_*.py")
        for name in _test_names(path.stem)
        if name.startswith(("test_at_i", "test_at_w"))
    }
    assert named <= mapped, f"not in PLATFORM: {sorted(named - mapped)}"


def test_b47_install_run_carries_the_installed_atw_checks() -> None:
    """The AT-I1 install feeds tests/b47_installed_atw.py to the installed web container."""
    source = (TESTS / "test_b05b_start.py").read_text(encoding="utf-8")
    assert "b47_installed_atw.py" in source and "BIDSUITE_B47_RUN=1" in source
    assert [test_id for test_id, _ in atw.CHECKS] == ["AT-W1", "AT-W3", "AT-W2", "AT-W4"]


@pytest.mark.skip(
    reason="TODO(design): the offline bundle (4.2, 4.5) is not built by any 12.4 row; "
    "AT-I3 cannot run on 26.04 or 24.04 until it is"
)
def test_at_i3_offline_bundle() -> None:
    """AT-I3: On the same barebones install, the install succeeds with networking disabled."""
    raise AssertionError("the offline bundle is not built")


@pytest.mark.django_db
def test_b47_installed_atw_checks_on_the_test_database(
    settings: SettingsWrapper, tmp_path: Path, clamd: b13a.FakeClamd
) -> None:
    """The installed-stack checks, here on SQLite with the SAMPLE clamd and the real bid hook."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    settings.BIDSUITE_SCAN_ADDRESS = f"127.0.0.1:{clamd.port}"
    seeder = atw.Run("testserver").account("seeder", Role.ADMINISTRATOR)
    sample = SimpleUploadedFile("SAMPLE B47 reference.txt", b"SAMPLE B47 master file\n")
    publish_version(seeder, "Reference", sample, True)  # the installed run has seeded entries

    assert atw.run_all("testserver") == dict.fromkeys(("AT-W1", "AT-W3", "AT-W2", "AT-W4"), "PASS")
    assert atw.EICAR in clamd.received  # AT-W4 went through the scanner
    # PostgreSQL refuses text longer than a varchar column; SQLite stores it. On the
    # installed run (CI, 2026-12-17) AT-W3 failed on change-log rows whose record_id (the
    # str of a composite key) ran past 64 characters. Check every text column here too.
    assert _too_long() == []


def _too_long() -> list[str]:
    found = []
    for model in apps.get_models():
        if model._meta.managed is False or model._meta.proxy:
            continue
        for column in model._meta.concrete_fields:
            if isinstance(column, models.CharField) and column.max_length:
                over = model._default_manager.annotate(_n=Length(column.attname))
                if over.filter(_n__gt=column.max_length).exists():
                    found.append(f"{model._meta.label}.{column.name} > {column.max_length}")
    return found
