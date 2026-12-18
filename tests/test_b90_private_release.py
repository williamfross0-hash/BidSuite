"""B90: install from a private GitHub repository with read-only tokens, and the form library
seeded at install (design 4.2 steps 3, 4 and 7, 4.5, 7.10). SAMPLE tokens only; no network:
curl and docker are replaced by shell functions that record their arguments.
"""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "installer" / "install.sh"
SAMPLE_TOKEN = "github_pat_SAMPLE0000000000000000000000"  # noqa: S105 (made up)  # pragma: allowlist secret
FAKES = r"""
curl() {  # records its arguments; answers like the GitHub REST API
  printf '%s\n' "curl $*" >> "$LOG"
  local out="" a prev=""
  for a in "$@"; do [[ "$prev" == -o ]] && out="$a"; prev="$a"; done
  case "$*" in
    *"/releases/tags/"*)
      printf '{"assets": [{"name": "release-manifest.json", "id": 41}]}' > "$out" ;;
    *"/releases/assets/41"*) printf 'SAMPLE manifest' > "$out" ;;
    *"/public/"*) printf '%s' "${CODE:-200}"; [[ "${CODE:-200}" != 200 ]] || : > "$out" ;;
    *) return 22 ;;
  esac
}
docker() { printf '%s\n' "docker $* config=$DOCKER_CONFIG stdin=$(cat)" >> "$LOG"; }
"""


def _run(
    tmp_path: Path, body: str, secrets: Path | None = None
) -> tuple[subprocess.CompletedProcess[str], str]:
    install = INSTALL
    if secrets is not None:  # SECRETS_DIR is read-only once set; point a copy elsewhere
        install = tmp_path / "install.sh"
        install.write_text(
            INSTALL.read_text(encoding="utf-8").replace(
                'readonly SECRETS_DIR="$CONFIG_DIR/secrets"', f'readonly SECRETS_DIR="{secrets}"'
            ),
            encoding="utf-8",
        )
    token = tmp_path / "token"
    token.write_text(SAMPLE_TOKEN + "\n", encoding="utf-8")
    log = tmp_path / "log"
    script = (
        f'. "{install}"\n{FAKES}\nLOG="{log}"\n'
        "RELEASE_BASE_URL=https://github.com/sample-owner/sample-repo/releases/download/v9.9.9\n"
        f'GH_TOKEN_FILE="{token}"\n{body}\n'
    )
    done = subprocess.run(  # noqa: S603
        ["bash", "-c", script],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        env={"BIDSUITE_INSTALL_SOURCED": "1", "PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
    )
    return done, log.read_text(encoding="utf-8") if log.exists() else ""


def test_release_files_come_through_the_api_without_the_token_on_a_command_line(
    tmp_path: Path,
) -> None:
    out = tmp_path / "out"
    out.mkdir()
    done, log = _run(tmp_path, f'fetch release-manifest.json "{out}"; ls "$AUTH_DIR"')
    assert done.returncode == 0, done.stderr
    assert (out / "release-manifest.json").read_text() == "SAMPLE manifest"
    assert "api.github.com/repos/sample-owner/sample-repo/releases/tags/v9.9.9" in log
    assert "api.github.com/repos/sample-owner/sample-repo/releases/assets/41" in log
    assert "Accept: application/octet-stream" in log and SAMPLE_TOKEN not in log
    assert "headers" in done.stdout  # the token travels in a header file


def test_missing_asset_and_bad_token_stop(tmp_path: Path) -> None:
    done, _ = _run(tmp_path, f'fetch install.sh "{tmp_path}"')
    assert done.returncode == 1 and "has no file named install.sh" in done.stderr
    done, _ = _run(tmp_path, 'printf "not a token" > "$GH_TOKEN_FILE"; read_token "$GH_TOKEN_FILE"')
    assert done.returncode == 1 and "does not look like a GitHub token" in done.stderr


def test_images_sign_in_to_ghcr_in_a_temporary_config(tmp_path: Path) -> None:
    done, log = _run(tmp_path, "ghcr_login")  # only a release token: images are public
    assert done.returncode == 0 and "docker login" not in log
    done, _ = _run(tmp_path, 'GHCR_TOKEN_FILE="$GH_TOKEN_FILE"; ghcr_login')
    assert done.returncode == 1 and "--ghcr-user" in done.stderr
    done, _ = _run(tmp_path, 'GHCR_TOKEN_FILE="$GH_TOKEN_FILE"; GHCR_USER=-x; ghcr_login')
    assert done.returncode == 1 and "not a GitHub user name" in done.stderr
    body = 'GHCR_TOKEN_FILE="$GH_TOKEN_FILE"; GHCR_USER=sample-user; ghcr_login; ghcr_logout'
    done, log = _run(tmp_path, body + '; echo "left=${DOCKER_CONFIG:-none}"')
    assert done.returncode == 0, done.stderr
    assert "docker login ghcr.io --username=sample-user --password-stdin" in log
    assert f"stdin={SAMPLE_TOKEN}" in log and "/docker" in log
    assert "docker logout ghcr.io" in log and "left=none" in done.stdout


def test_public_downloads_keep_their_old_failures(tmp_path: Path) -> None:
    base = "RELEASE_BASE_URL=https://github.com/o/r/releases/download/public; GH_TOKEN_FILE="
    done, _ = _run(tmp_path, f'{base}; fetch install.sh "{tmp_path}"')
    assert done.returncode == 0, done.stderr
    done, _ = _run(tmp_path, f'{base}; CODE=503; fetch install.sh "{tmp_path}"')
    assert done.returncode == 1 and "(HTTP 503)" in done.stderr
    # a refusal on an unattended run says which options to give instead of prompting
    done, _ = _run(tmp_path, f'{base}; CODE=404; ANSWERS_FILE=x; fetch install.sh "{tmp_path}"')
    assert done.returncode == 1 and "--github-token-file" in done.stderr


def test_kept_tokens_are_checked_and_replaced_whole(tmp_path: Path) -> None:
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    body = (
        "GHCR_USER=sample-user; keep_tokens; "
        f'stat -c %a "{secrets}/github_token" "{secrets}/ghcr_user"'
    )
    done, _ = _run(tmp_path, body, secrets)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split()[-2:] == ["400", "400"]
    assert (secrets / "github_token").read_text().strip() == SAMPLE_TOKEN
    assert "delete the token files" in done.stdout
    done, _ = _run(tmp_path, 'printf bad > "$GH_TOKEN_FILE"; keep_tokens', secrets)
    assert done.returncode == 1 and "does not look like a GitHub token" in done.stderr


def test_install_asks_for_tokens_seeds_forms_and_keeps_tokens() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    assert "--github-token-file FILE" in text and "--ghcr-token-file FILE" in text
    assert "read -rs t < /dev/tty" in text  # a typed token is never echoed
    assert "{ : > /dev/tty; } 2>/dev/null" in text  # no terminal: stop with the options
    assert "manage seed_forms" in text and "keep_tokens" in text and "kept_tokens" in text
    script = (ROOT / "installer" / "bidsuite.sh").read_text(encoding="utf-8")
    assert 'latest_asset "$url" "$f"' in script and "$SECRETS_DIR/github_token" in script
