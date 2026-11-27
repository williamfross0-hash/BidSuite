"""B01a: the empty app boots and answers /healthz; production refuses to start without secrets."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.management import call_command
from django.test import Client

REPO = Path(__file__).resolve().parents[1]


def test_system_check_passes() -> None:
    call_command("check", fail_level="WARNING")


def test_healthz_answers_ok_without_sign_in() -> None:
    response = Client().get("/healthz")
    assert response.status_code == 200
    assert response.content == b"ok"


def test_healthz_refuses_post() -> None:
    assert Client().post("/healthz").status_code == 405


# SAMPLE sign-in install values (B11a); prod refuses to start without them.
SAMPLE_SIGNIN = {
    "BIDSUITE_SECURITY_PROFILE": "Standard",
    "BIDSUITE_SIGNIN_MODE": "local",
    "BIDSUITE_LOCKOUT_FAILURES": "5",
    "BIDSUITE_SESSION_IDLE_MINUTES": "15",
    "BIDSUITE_SESSION_END_MINUTES": "480",
}


def _import_prod(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    clean = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("DJANGO_", "POSTGRES_", "BIDSUITE_"))
    }
    clean.update(SAMPLE_SIGNIN)
    clean.update(env)
    return subprocess.run(  # noqa: S603  (fixed arguments, test only)
        [sys.executable, "-c", "import app.config.settings.prod"],
        cwd=REPO,
        env=clean,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "missing", ["DJANGO_SECRET_KEY", "DJANGO_ALLOWED_HOSTS", "POSTGRES_PASSWORD"]
)
def test_prod_refuses_to_start_without_each_secret(missing: str) -> None:
    env = {
        "DJANGO_SECRET_KEY": "SAMPLE-not-a-real-key",
        "DJANGO_ALLOWED_HOSTS": "bidsuite.sample.test",
        "POSTGRES_PASSWORD": "SAMPLE-not-a-real-password",
    }
    del env[missing]
    result = _import_prod(env)
    assert result.returncode != 0
    assert missing in result.stderr


def test_prod_reads_secret_from_file(tmp_path: Path) -> None:
    key_file = tmp_path / "secret_key"
    key_file.write_text("SAMPLE-key-from-file\n", encoding="utf-8")
    result = _import_prod(
        {
            "DJANGO_SECRET_KEY_FILE": str(key_file),
            "DJANGO_ALLOWED_HOSTS": "bidsuite.sample.test",
            "POSTGRES_PASSWORD": "SAMPLE-not-a-real-password",
        }
    )
    assert result.returncode == 0, result.stderr


def test_prod_refuses_to_start_without_sign_in_values() -> None:
    env = {
        "DJANGO_SECRET_KEY": "SAMPLE-not-a-real-key",
        "DJANGO_ALLOWED_HOSTS": "bidsuite.sample.test",
        "POSTGRES_PASSWORD": "SAMPLE-not-a-real-password",
        "BIDSUITE_SIGNIN_MODE": "",
    }
    result = _import_prod(env)
    assert result.returncode != 0
    assert "BIDSUITE_SIGNIN_MODE" in result.stderr


def test_lockfile_is_hashed() -> None:
    lock = (REPO / "uv.lock").read_text(encoding="utf-8")
    assert "sha256:" in lock
