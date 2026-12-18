"""B03: release manifest, end-of-life check (AT-I2) and the keyless signing workflow.

All manifests, digests and dates here are SAMPLE values. The signing workflow cannot run
without GitHub; its structure is checked here and its syntax by actionlint (BLOCKNOTES B03).
"""

import datetime as dt
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "deploy" / "release_manifest.py"
COMPONENTS = REPO / "deploy" / "components.json"
COMPOSE = REPO / "deploy" / "compose.yaml"
RELEASE_WF = REPO / ".github" / "workflows" / "release.yml"
CI_WF = REPO / ".github" / "workflows" / "ci.yml"

SAMPLE_DIGEST_A = "sha256:" + "0123456789abcdef" * 4  # pragma: allowlist secret (SAMPLE)
SAMPLE_DIGEST_B = "sha256:" + "fedcba9876543210" * 4  # pragma: allowlist secret (SAMPLE)


def _load_tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release_manifest", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["release_manifest"] = module
    spec.loader.exec_module(module)
    return module


rm = _load_tool()


def _sample_manifest(expired_until: str = "2026-01-31") -> dict[str, Any]:
    return {
        "schema": 1,
        "release": "v0.0.0-SAMPLE",
        "created": "2026-01-01",
        "components": [
            {
                "name": "sample-proxy",
                "kind": "image",
                "image": "sample/proxy:1",
                "version": "1.0.0-SAMPLE",
                "image_digest": SAMPLE_DIGEST_A,
                "supported_until": "2030-12-31",
                "supported_until_source": "SAMPLE",
            },
            {
                "name": "sample-framework",
                "kind": "package",
                "in_image": "sample-app",
                "version": "2.0.0-SAMPLE",
                "image_digest": SAMPLE_DIGEST_B,
                "supported_until": expired_until,
                "supported_until_source": "SAMPLE",
            },
        ],
    }


def _run_check(tmp_path: Path, manifest: object, today: str) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "release-manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return subprocess.run(  # noqa: S603
        [sys.executable, "-I", str(TOOL), "check", str(path), "--today", today],
        capture_output=True,
        text=True,
        check=False,
    )


# --- AT-I2 -----------------------------------------------------------------------------


def test_at_i2_end_of_life_refusal(tmp_path: Path) -> None:
    """AT-I2: a manifest listing a component past its supported-until date stops the check."""
    result = _run_check(tmp_path, _sample_manifest("2026-01-31"), today="2026-02-01")
    assert result.returncode == 1
    assert "REFUSED" in result.stderr
    assert "sample-framework: past its supported-until date 2026-01-31" in result.stderr
    assert "sample-proxy" not in result.stderr

    ok = _run_check(tmp_path, _sample_manifest("2026-01-31"), today="2026-01-30")
    assert ok.returncode == 0, ok.stderr
    assert ok.stdout.startswith("OK")


def test_supported_until_date_itself_still_passes() -> None:
    manifest = _sample_manifest("2026-01-31")
    assert rm.check_manifest(manifest, dt.date(2026, 1, 31)) == []
    assert rm.check_manifest(manifest, dt.date(2026, 2, 1)) != []


@pytest.mark.parametrize("value", [None, "", "Not verified", "Unknown", "2026-02-30", "31/01/2026"])
def test_missing_or_unreadable_date_is_refused(value: object) -> None:
    manifest = _sample_manifest()
    manifest["components"][1]["supported_until"] = value
    if value is None:
        del manifest["components"][1]["supported_until"]
    problems = rm.check_manifest(manifest, dt.date(2026, 1, 1))
    assert problems == ["sample-framework: supported-until date missing or not YYYY-MM-DD"]


def test_bad_digest_version_and_duplicates_are_refused() -> None:
    manifest = _sample_manifest("2030-01-01")
    manifest["components"][0]["image_digest"] = "sample/proxy:1"
    manifest["components"][1]["version"] = "Not verified"
    manifest["components"].append(dict(manifest["components"][0]))
    problems = rm.check_manifest(manifest, dt.date(2026, 1, 1))
    assert "sample-proxy: image digest missing or not sha256:<64 hex>" in problems
    assert "sample-framework: exact version missing" in problems
    assert "sample-proxy: listed twice" in problems


@pytest.mark.parametrize("manifest", [[], {}, {"schema": 1, "release": "v1", "components": []}])
def test_empty_or_malformed_manifest_is_refused(manifest: object) -> None:
    assert rm.check_manifest(manifest, dt.date(2026, 1, 1)) != []


def test_unreadable_manifest_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "release-manifest.json"
    path.write_text("{not json", encoding="utf-8")
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-I", str(TOOL), "check", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "cannot read manifest" in result.stderr


# --- build -----------------------------------------------------------------------------


def _sample_components() -> dict[str, Any]:
    return {
        "schema": 1,
        "components": [
            {
                "name": "sample-app",
                "kind": "image",
                "image": "built",
                "version": "release",
                "supported_until": "2030-01-01",
                "supported_until_source": "SAMPLE",
            },
            {
                "name": "django",
                "kind": "package",
                "in_image": "sample-app",
                "version": "uv.lock",
                "supported_until": "2030-01-01",
                "supported_until_source": "SAMPLE",
            },
        ],
    }


def test_build_reads_lock_and_digests_and_passes_check() -> None:
    manifest = rm.build_manifest(
        _sample_components(),
        {"django": "6.1.3"},
        "v0.0.0-SAMPLE",
        {"sample-app": SAMPLE_DIGEST_A},
        dt.date(2026, 1, 1),
    )
    by_name = {c["name"]: c for c in manifest["components"]}
    assert by_name["sample-app"]["version"] == "v0.0.0-SAMPLE"
    assert by_name["django"]["version"] == "6.1.3"
    assert by_name["django"]["image_digest"] == SAMPLE_DIGEST_A
    assert rm.check_manifest(manifest, dt.date(2026, 1, 1)) == []


def test_build_refuses_missing_digest_and_unlocked_package() -> None:
    with pytest.raises(rm.Refused) as exc:
        rm.build_manifest(_sample_components(), {}, "v0.0.0-SAMPLE", {}, dt.date(2026, 1, 1))
    assert "django: not found in uv.lock" in exc.value.problems
    assert "sample-app: no sha256 digest given for image sample-app" in exc.value.problems


def test_shipped_components_file_is_filled_with_dated_sources() -> None:
    """Release v1.0.0 (2026-12-18): a person-confirmed date and a source for every component.

    Each source must say where its date came from; build then succeeds with SAMPLE digests.
    """
    doc = json.loads(COMPONENTS.read_text(encoding="utf-8"))
    for comp in doc["components"]:
        assert rm.parse_date(comp["supported_until"]) is not None, comp["name"]
        assert comp["supported_until_source"] not in rm.PLACEHOLDERS, comp["name"]
        assert comp["version"] not in rm.PLACEHOLDERS, comp["name"]
    digests = {"bidsuite-app": SAMPLE_DIGEST_A}
    digests.update({name: SAMPLE_DIGEST_B for name, _ in rm.third_party_images(doc)})
    locked = rm._lock_versions(REPO / "uv.lock")
    manifest = rm.build_manifest(doc, locked, "v0.0.0-SAMPLE", digests, dt.date(2026, 12, 18))
    assert rm.check_manifest(manifest, dt.date(2026, 12, 18)) == []


def test_components_list_matches_compose_images() -> None:
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    # Since B05a each image is ${BIDSUITE_IMAGE_<NAME>:-<default>}; compare the defaults.
    images = {
        name: re.sub(r"^\$\{BIDSUITE_IMAGE_[A-Z]+:-(.+)\}$", r"\1", svc["image"])
        for name, svc in compose["services"].items()
        if "image" in svc and "build" not in svc
    }
    pulled = {ref for ref in images.values() if not ref.startswith("bidsuite-app")}
    doc = json.loads(COMPONENTS.read_text(encoding="utf-8"))
    assert {ref for _, ref in rm.third_party_images(doc)} == pulled


# --- signing workflow structure (design 4.5) -------------------------------------------


def _workflow() -> dict[Any, Any]:
    data: dict[Any, Any] = yaml.safe_load(RELEASE_WF.read_text(encoding="utf-8"))
    return data


def _release_steps() -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = _workflow()["jobs"]["release"]["steps"]
    return steps


def _step_index(fragment: str) -> int:
    for index, step in enumerate(_release_steps()):
        if fragment in str(step.get("run", "")):
            return index
    raise AssertionError(f"no step runs {fragment!r}")


def test_release_runs_on_version_tags_after_ci() -> None:
    wf = _workflow()
    triggers = wf[True] if True in wf else wf["on"]  # YAML 1.1 reads "on" as True
    assert triggers["push"]["tags"] == ["v*"]
    assert wf["jobs"]["test"]["uses"] == "./.github/workflows/ci.yml"
    assert wf["jobs"]["release"]["needs"] == "test"
    ci = yaml.safe_load(CI_WF.read_text(encoding="utf-8"))
    assert "workflow_call" in (ci[True] if True in ci else ci["on"])


def test_signing_is_keyless_with_oidc() -> None:
    perms = _workflow()["jobs"]["release"]["permissions"]
    assert perms["id-token"] == "write"
    text = RELEASE_WF.read_text(encoding="utf-8")
    assert "--key" not in text
    assert "COSIGN_PRIVATE_KEY" not in text and "COSIGN_PASSWORD" not in text
    assert "release.yml@refs/tags/" in text
    assert "https://token.actions.githubusercontent.com" in text


def test_check_runs_before_anything_is_signed_or_published() -> None:
    check = _step_index("release_manifest.py check")
    assert _step_index("release_manifest.py build") < check
    assert check < _step_index("cosign sign --yes")
    assert check < _step_index("cosign sign-blob")
    assert check < _step_index("gh release create")


def test_image_signed_by_digest_and_release_carries_offline_materials() -> None:
    sign = _release_steps()[_step_index("cosign sign --yes")]["run"]
    assert "@${APP_DIGEST}" in sign
    publish = _release_steps()[_step_index("gh release create")]["run"]
    for asset in (
        "release-manifest.json",
        "release-manifest.json.sigstore.json",  # renamed in B04: <file>.sigstore.json
        "sigstore-trusted-root.json",
    ):
        assert asset in publish
