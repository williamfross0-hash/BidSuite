"""B02: the five-container stack of design 4.4 starts locally and its health check passes.

The file checks need only the docker CLI. The stack test also needs a running Docker
daemon; it builds the image, starts the stack under a separate project name with
temporary folders and SAMPLE secrets, and removes everything afterwards.
Set BIDSUITE_SKIP_STACK=1 to skip the stack test.
"""

import base64
import json
import os
import secrets
import shutil
import ssl
import subprocess
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[1]
COMPOSE = REPO / "deploy" / "compose.yaml"
OVERRIDE = REPO / "tests" / "compose.test.yaml"
BUILD_OVERRIDE = REPO / "tests" / "compose.test.build.yaml"  # B02c
SERVICES = {"proxy", "web", "worker", "db", "scan"}
PROJECT = "bidsuite-b02-test"
CA_IN_PROXY = "/data/caddy/pki/authorities/local/root.crt"

needs_cli = pytest.mark.skipif(shutil.which("docker") is None, reason="docker CLI not found")


def _docker_running() -> bool:
    if shutil.which("docker") is None:
        return False
    result = subprocess.run(["docker", "info"], capture_output=True, check=False)  # noqa: S607
    return result.returncode == 0


def _config(env: dict[str, str]) -> dict[str, Any]:
    result = subprocess.run(  # noqa: S603
        ["docker", "compose", "-f", str(COMPOSE), "config", "--format", "json"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, **env},
    )
    config: dict[str, Any] = json.loads(result.stdout)
    return config


@pytest.fixture(scope="module")
def config(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    if shutil.which("docker") is None:
        pytest.skip("docker CLI not found")
    folder = tmp_path_factory.mktemp("secrets")
    return _config(
        {"BIDSUITE_HOSTNAME": "bidsuite.sample.test", "BIDSUITE_SECRETS_DIR": str(folder)}
    )


def _mounts(service: dict[str, Any]) -> set[tuple[str, str]]:
    return {(v.get("source", ""), v["target"]) for v in service.get("volumes", [])}


@needs_cli
def test_compose_has_exactly_the_five_containers(config: dict[str, Any]) -> None:
    assert set(config["services"]) == SERVICES


@needs_cli
def test_worker_uses_the_web_image(config: dict[str, Any]) -> None:
    services = config["services"]
    assert services["worker"]["image"] == services["web"]["image"]


@needs_cli
def test_only_the_proxy_publishes_ports(config: dict[str, Any]) -> None:
    for name, service in config["services"].items():
        published = {int(p["target"]) for p in service.get("ports", [])}
        assert published == ({80, 443} if name == "proxy" else set()), name


@needs_cli
def test_host_folders_match_design_4_4(config: dict[str, Any]) -> None:
    services = config["services"]
    files = ("/srv/bidsuite/files", "/srv/bidsuite/files")
    assert files in _mounts(services["web"])
    assert files in _mounts(services["worker"])
    assert ("/srv/bidsuite/backups", "/srv/bidsuite/backups") in _mounts(services["worker"])
    assert ("/srv/bidsuite/db", "/var/lib/postgresql") in _mounts(services["db"])
    assert not any(src.startswith("/srv/") for src, _ in _mounts(services["scan"]))
    assert not any(src.startswith("/srv/") for src, _ in _mounts(services["proxy"]))


@needs_cli
def test_every_container_has_a_health_check(config: dict[str, Any]) -> None:
    for name, service in config["services"].items():
        assert service.get("healthcheck", {}).get("test"), name


@needs_cli
def test_secrets_arrive_as_files_only(config: dict[str, Any]) -> None:
    for name, service in config["services"].items():
        for key in service.get("environment", {}):
            if "PASSWORD" in key or "SECRET" in key:
                assert key.endswith("_FILE"), f"{name}: {key}"
    assert set(config["secrets"]) == {
        "django_secret_key",
        "postgres_password",
        "db_postgres_password",  # B05a: the database's own copy (owner 999 when installed)
        "sso_client_secret",  # B05a: /dev/null unless sso or both mode
        "ai_key",  # B87: encrypts AI connector keys
    }


def test_compose_refuses_to_start_without_hostname_and_secrets() -> None:
    if shutil.which("docker") is None:
        pytest.skip("docker CLI not found")
    env = {k: v for k, v in os.environ.items() if not k.startswith("BIDSUITE_")}
    result = subprocess.run(  # noqa: S603
        ["docker", "compose", "-f", str(COMPOSE), "config", "--quiet"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert result.returncode != 0
    assert "BIDSUITE_" in result.stderr


_PROXY_KEYS = ("HTTPS_PROXY", "https_proxy", "NO_PROXY", "no_proxy", "BIDSUITE_EXTRA_CA")


def _test_config(tmp_path: Path, **extra: str) -> dict[str, Any]:
    """The merged stack-test configuration for an environment without, or with, a proxy."""
    env = {k: v for k, v in os.environ.items() if k not in _PROXY_KEYS}
    env |= {
        "BIDSUITE_HOSTNAME": "localhost",
        "BIDSUITE_SECRETS_DIR": str(tmp_path),
        "BIDSUITE_TEST_ROOT": str(tmp_path),
        **extra,
    }
    overrides = [arg for path in _override_files(env) for arg in ("-f", str(path))]
    result = subprocess.run(  # noqa: S603
        ["docker", "compose", "-f", str(COMPOSE), *overrides, "config", "--format", "json"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    config: dict[str, Any] = json.loads(result.stdout)
    return config


@needs_cli
def test_b02c_plain_runner_builds_without_extra_entitlements(tmp_path: Path) -> None:
    config = _test_config(tmp_path)
    build = config["services"]["web"]["build"]
    assert "network" not in build
    assert not build.get("secrets")
    assert "extra_ca" not in config.get("secrets", {})


@needs_cli
def test_b02c_proxied_network_keeps_the_build_options(tmp_path: Path) -> None:
    ca = tmp_path / "sample-ca.crt"
    ca.write_text("SAMPLE\n", encoding="utf-8")
    # Compose lists a build arg only when its variable is set, so set both (SAMPLE values).
    config = _test_config(
        tmp_path,
        HTTPS_PROXY="http://127.0.0.1:3128",
        NO_PROXY="localhost",
        BIDSUITE_EXTRA_CA=str(ca),
    )
    build = config["services"]["web"]["build"]
    assert build["network"] == "host"
    assert set(build["args"]) >= {"HTTPS_PROXY", "NO_PROXY"}
    assert [s["source"] for s in build["secrets"]] == ["extra_ca"]
    assert config["secrets"]["extra_ca"]["file"] == str(ca)


# --- "Done when": stack starts locally; health check passes -------------------------


def _override_files(env: dict[str, str]) -> list[Path]:
    """The test overrides; the proxy build options only where a proxy or extra CA is set.

    B02c: Compose builds through bake on the GitHub runner refuse ``network: host`` and a
    build secret read from a file without extra --allow entitlements; that runner has
    neither a proxy nor an extra CA, so it builds without them.
    """
    files = [OVERRIDE]
    if env.get("HTTPS_PROXY") or env.get("https_proxy") or env.get("BIDSUITE_EXTRA_CA"):
        files.append(BUILD_OVERRIDE)
    return files


def _compose(env: dict[str, str], *args: str, timeout: int = 900) -> str:
    overrides = [arg for path in _override_files(env) for arg in ("-f", str(path))]
    cmd = ["docker", "compose", "-p", PROJECT, "-f", str(COMPOSE), *overrides, *args]
    result = subprocess.run(  # noqa: S603
        cmd, capture_output=True, text=True, check=False, env=env, timeout=timeout
    )
    if result.returncode != 0:
        raise AssertionError(f"{' '.join(args)} failed:\n{result.stdout}\n{result.stderr}")
    return result.stdout


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    if os.environ.get("BIDSUITE_SKIP_STACK") == "1":
        pytest.skip("BIDSUITE_SKIP_STACK=1")
    if not _docker_running():
        pytest.skip("Docker daemon not running")
    root = tmp_path_factory.mktemp("srv_bidsuite")
    for name in ("files", "backups", "db", "secrets"):
        (root / name).mkdir()
    # SAMPLE secrets, generated per run and deleted with the temporary folder.
    (root / "secrets" / "django_secret_key").write_text(secrets.token_urlsafe(48), "utf-8")
    ai_key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()  # B87 (Fernet key)
    (root / "secrets" / "ai_key").write_text(ai_key, "utf-8")
    password = secrets.token_urlsafe(48)
    for name in ("postgres_password", "db_postgres_password"):  # one copy per reader (B05a)
        (root / "secrets" / name).write_text(password, encoding="utf-8")
    for path in (root / "secrets").iterdir():
        path.chmod(0o644)  # readable by the container users (the installer uses owner + 0400)
    port = os.environ.get("BIDSUITE_TEST_HTTPS_PORT", "18443")
    env = {
        **os.environ,
        "BIDSUITE_HOSTNAME": "localhost",
        "BIDSUITE_SECRETS_DIR": str(root / "secrets"),
        "BIDSUITE_TEST_ROOT": str(root),
        "BIDSUITE_TEST_HTTPS_PORT": port,
    }
    try:
        _compose(env, "up", "-d", "--build", "--wait", "--wait-timeout", "600")
        yield env
    finally:
        _compose(env, "down", "--volumes", "--remove-orphans", timeout=300)
        # The db container owns its data files; remove them from inside a container.
        subprocess.run(  # noqa: S603
            ["docker", "run", "--rm", "-v", f"{root}:/x", "postgres:18", "rm", "-rf", "/x/db"],  # noqa: S607
            capture_output=True,
            check=False,
        )


def test_all_five_containers_are_healthy(stack: dict[str, str]) -> None:
    rows = [json.loads(line) for line in _compose(stack, "ps", "--format", "json").splitlines()]
    health = {row["Service"]: row["Health"] for row in rows}
    assert health == dict.fromkeys(SERVICES, "healthy")


def test_healthz_answers_ok_over_https_through_the_proxy(
    stack: dict[str, str], tmp_path: Path
) -> None:
    ca = tmp_path / "root.crt"
    ca.write_text(_compose(stack, "exec", "-T", "proxy", "cat", CA_IN_PROXY), encoding="utf-8")
    context = ssl.create_default_context(cafile=str(ca))
    url = f"https://localhost:{stack['BIDSUITE_TEST_HTTPS_PORT']}/healthz"
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context)
    )
    for attempt in range(10):
        try:
            with opener.open(url, timeout=10) as response:
                assert response.status == 200
                assert response.read() == b"ok"
                return
        except OSError:
            if attempt == 9:
                raise
            time.sleep(3)
