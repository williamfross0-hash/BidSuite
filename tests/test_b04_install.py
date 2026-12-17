"""B04: install.sh part 1 (design 4.2 steps 1-4, 4.5) reaches image pull on barebones Ubuntu.

Static checks need nothing. The container tests need a running Docker daemon. They run the
stamped installer as root in the official ubuntu:26.04 and ubuntu:24.04 images (24.04 with
Sigstore's real cosign package, B47b1), which lack
python3, curl, gpg, ss, timedatectl and systemctl (a stand-in for the minimized Ubuntu
Server install; the real minimized install is Not verified here). Full runs are privileged
containers on their own network, so the Docker Engine the installer installs can run
without touching the host's; preflight-only runs use host networking (no engine starts).
SAMPLE stand-ins (tests/b04/stubs) replace cosign, systemctl and timedatectl; the release
is a SAMPLE manifest served over HTTPS and SAMPLE images in a local registry, both reached
through the Docker host gateway as sample-release.test and sample-registry.test.
Set BIDSUITE_SKIP_STACK=1 (or BIDSUITE_SKIP_INSTALL=1) to skip the container tests.
Behind a TLS-re-signing proxy set BIDSUITE_EXTRA_CA=<CA file>.
"""

import functools
import http.server
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import threading
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
INSTALL = REPO / "installer" / "install.sh"
STAMP = REPO / "installer" / "stamp.sh"
BIDSUITE = REPO / "installer" / "bidsuite.sh"  # B06a
STUBS = REPO / "tests" / "b04" / "stubs"
RELEASE_WF = REPO / ".github" / "workflows" / "release.yml"
TAG = "v0.0.0-sample"
SAMPLE_REPO = "sample-org/bidsuite"
IDENTITY = f"https://github.com/{SAMPLE_REPO}/.github/workflows/release.yml@refs/tags/{TAG}"
INSTALLED = "bidsuite-b04-sample-installed:26.04"
INSTALLED_2404 = "bidsuite-b04-sample-installed:24.04"  # B47b1
# Signed files the release step downloads and verifies (B04; the last three since B05a).
RELEASE_FILES = (
    "release-manifest.json",
    "release_manifest.py",
    "answers.py",
    "compose.yaml",
    "Caddyfile",
    "bidsuite.sh",  # B06a: the bidsuite command
)
SOURCE_LINES = [
    line
    for line in INSTALL.read_text(encoding="utf-8").splitlines()
    if not line.lstrip().startswith("#")
]


def _run(*args: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, check=False, timeout=timeout)  # noqa: S603


# ---- Static checks ----------------------------------------------------------------------
def test_scripts_parse_and_pass_shellcheck() -> None:
    for script in (INSTALL, STAMP, BIDSUITE, *STUBS.iterdir()):
        assert _run("bash", "-n", str(script)).returncode == 0, script
    if shutil.which("shellcheck") is None:
        pytest.skip("shellcheck not installed (run: uvx --from shellcheck-py shellcheck ...)")
    result = _run("shellcheck", "-s", "bash", str(INSTALL), str(STAMP), str(BIDSUITE))
    assert result.returncode == 0, result.stdout


def test_never_wget_or_convenience_script() -> None:
    code = "\n".join(SOURCE_LINES)
    assert not re.search(r"\bwget\b", code)
    assert "get.docker.com" not in code
    assert "https://download.docker.com/linux/ubuntu" in code


def test_docker_key_fingerprint_and_signer_issuer_are_pinned() -> None:
    code = "\n".join(SOURCE_LINES)
    assert re.search(r'DOCKER_KEY_FPR="[0-9A-F]{40}"', code)
    assert 'SIGNER_ISSUER="https://token.actions.githubusercontent.com"' in code
    assert code.count("--offline") == 2 and code.count("--certificate-identity ") == 2
    assert 'SUPPORTED_ARCHES="amd64 arm64"' in code and 'SUPPORTED_VERSIONS="26.04 24.04"' in code


def test_sigstore_cosign_is_pinned_by_sha256() -> None:
    """B47b1: Sigstore's cosign release package, one pinned SHA-256 per architecture."""
    code = "\n".join(SOURCE_LINES)
    assert 'COSIGN_VERSION="2.6.2"' in code
    assert (
        'COSIGN_URL="https://github.com/sigstore/cosign/releases/download/v$COSIGN_VERSION"' in code
    )
    assert re.search(r'COSIGN_SHA256_AMD64="[0-9a-f]{64}"', code)
    assert re.search(r'COSIGN_SHA256_ARM64="[0-9a-f]{64}"', code)
    assert 'sha256sum "$tmp/$deb"' in code and "cosign is not in this Ubuntu" in code


def test_unstamped_installer_refuses() -> None:
    result = _run("bash", str(INSTALL))
    assert result.returncode == 1
    assert "not stamped by the release pipeline" in result.stderr


def test_stamp_fills_every_value(tmp_path: Path) -> None:
    out = tmp_path / "install.sh"
    result = _run(
        str(STAMP),
        "--repo",
        SAMPLE_REPO,
        "--tag",
        TAG,
        "--app-image",
        "ghcr.io/sample-org/bidsuite-app",
        str(INSTALL),
        str(out),
    )
    assert result.returncode == 0, result.stderr
    text = out.read_text(encoding="utf-8")
    assert f'SIGNER_IDENTITY="{IDENTITY}"' in text
    assert f'RELEASE_BASE_URL="https://github.com/{SAMPLE_REPO}/releases/download/{TAG}"' in text
    assert f'RELEASE_LATEST_URL="https://github.com/{SAMPLE_REPO}/releases/latest/download"' in text
    assert not re.search(r'^[A-Z_]+="@[A-Z_]+@"', text, re.M)
    bad = _run(str(STAMP), "--repo", "x", "--tag", TAG, "--app-image", "a", str(INSTALL), str(out))
    assert bad.returncode == 2


def test_release_workflow_stamps_signs_and_attaches_installer_files() -> None:
    text = RELEASE_WF.read_text(encoding="utf-8")
    assert "installer/stamp.sh" in text
    assert "for f in release-manifest.json install.sh release_manifest.py" in text
    assert "answers.py compose.yaml Caddyfile bidsuite.sh; do" in text  # B05a, B06a
    for asset in (
        "answers.py.sigstore.json",
        "compose.yaml.sigstore.json",
        "Caddyfile.sigstore.json",
        "bidsuite.sh.sigstore.json",
        "install.sh.sigstore.json",
        "release_manifest.py.sigstore.json",
        "release-manifest.json.sigstore.json",
        "sigstore-trusted-root.json",
    ):
        assert asset in text


# ---- Container fixtures -----------------------------------------------------------------
def _docker_ok() -> bool:
    return shutil.which("docker") is not None and _run("docker", "info").returncode == 0


needs_docker = pytest.mark.skipif(
    os.environ.get("BIDSUITE_SKIP_STACK") == "1"
    or os.environ.get("BIDSUITE_SKIP_INSTALL") == "1"
    or not _docker_ok(),
    reason="needs a Docker daemon (or skipped by BIDSUITE_SKIP_STACK / BIDSUITE_SKIP_INSTALL)",
)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("0.0.0.0", 0))  # noqa: S104
        port: int = s.getsockname()[1]
        return port


def _wait_for_registry(port: int, seconds: int = 60) -> None:
    """Wait until the throwaway registry answers /v2/ (the earlier pushes failed with
    "connection reset by peer" seconds after it was started)."""
    for _ in range(seconds * 2):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/v2/", timeout=2) as r:  # noqa: S310
                if r.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.5)
    raise AssertionError(f"the SAMPLE registry on port {port} did not answer")


def _push(ref: str) -> str:
    assert _run("docker", "tag", "registry:2", ref).returncode == 0
    pushed = _run("docker", "push", ref, timeout=300)
    match = re.search(r"digest: (sha256:[0-9a-f]{64})", pushed.stdout)
    assert match, pushed.stdout + pushed.stderr
    return match.group(1)


def _write_release(folder: Path, components: list[dict[str, str]]) -> None:
    folder.mkdir()
    manifest = {"schema": 1, "release": TAG, "created": "2026-11-26", "components": components}
    (folder / "release-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    shutil.copy(REPO / "deploy" / "release_manifest.py", folder / "release_manifest.py")
    sources = ("installer/answers.py", "deploy/compose.yaml", "deploy/Caddyfile")  # B05a
    for source in (*sources, "installer/bidsuite.sh"):  # B06a
        shutil.copy(REPO / source, folder / Path(source).name)
    for name in RELEASE_FILES:
        (folder / f"{name}.sigstore.json").write_text('{"SAMPLE": "bundle"}', encoding="utf-8")
    (folder / "sigstore-trusted-root.json").write_text('{"SAMPLE": "root"}', encoding="utf-8")


class Env:
    def __init__(self, root: Path, https_port: int, reg_port: int) -> None:
        self.root, self.https_port, self.reg_port = root, https_port, reg_port
        self.registry = f"sample-registry.test:{reg_port}"

    def installer(self, release: str) -> Path:
        out = self.root / f"install-{release}.sh"
        result = _run(
            str(STAMP),
            "--repo",
            SAMPLE_REPO,
            "--tag",
            TAG,
            "--app-image",
            f"{self.registry}/sample/bidsuite-app",
            "--base-url",
            f"https://sample-release.test:{self.https_port}/{release}",
            "--latest-url",  # B06b: where bidsuite update looks (tests point it per update)
            f"https://sample-release.test:{self.https_port}/latest",
            str(INSTALL),
            str(out),
        )
        assert result.returncode == 0, result.stderr
        return out

    def run(
        self,
        image: str,
        release: str = "good",
        pre: str = "",
        post: str = "",
        stop_after: str = "images",
        extra: tuple[str, ...] = (),
        name: str | None = None,
        options: str = "",
        installer: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        mounts = [
            f"-v={installer or self.installer(release)}:/opt/bidsuite-install.sh:ro",
            f"-v={self.root / 'ca'}:/usr/local/share/ca-certificates/sample:ro",
            "--mount=type=volume,dst=/var/lib/docker",
        ]
        mounts += [f"-v={stub}:/usr/local/bin/{stub.name}:ro" for stub in STUBS.iterdir()]
        script = (
            f"echo {self.reg_port} > /etc/sample-registry-port\n{pre}\n"
            f"bash /opt/bidsuite-install.sh --stop-after {stop_after} {options}; rc=$?\n"
            f"{post}\nexit $rc"
        )
        life = [f"--name={name}"] if name else ["--rm"]
        if stop_after == "preflight":  # no Docker Engine starts: safe to share the host network
            net = ["--network=host"]
        else:
            net = [
                "--add-host=sample-release.test:host-gateway",
                "--add-host=sample-registry.test:host-gateway",
            ]
        return _run(
            "docker",
            "run",
            *life,
            "--privileged",
            *net,
            *mounts,
            *extra,
            image,
            "bash",
            "-c",
            script,
            timeout=1500,
        )


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Env]:
    root = tmp_path_factory.mktemp("b04")
    (root / "ca").mkdir()
    key, cert = root / "sample-localhost.key", root / "ca" / "sample-localhost.crt"
    made = _run(
        "openssl",
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-days",
        "2",
        "-subj",
        "/CN=sample-release.test",
        "-addext",
        "subjectAltName=DNS:sample-release.test",
        "-keyout",
        str(key),
        "-out",
        str(cert),
    )
    assert made.returncode == 0, made.stderr
    extra_ca = os.environ.get("BIDSUITE_EXTRA_CA")
    if extra_ca:
        shutil.copy(extra_ca, root / "ca" / "extra-ca.crt")
    reg_name = f"bidsuite-b04-registry-{os.getpid()}"
    reg_port = _free_port()
    started = _run(
        "docker", "run", "-d", "--rm", f"--name={reg_name}", f"-p={reg_port}:5000", "registry:2"
    )
    assert started.returncode == 0, started.stderr
    _wait_for_registry(reg_port)  # B05b: pushing before it listens reset the connection
    server: http.server.ThreadingHTTPServer | None = None
    try:
        local, registry = f"127.0.0.1:{reg_port}", f"sample-registry.test:{reg_port}"
        app = _push(f"{local}/sample/bidsuite-app:{TAG}")
        proxy = _push(f"{local}/sample-proxy:2.11")

        def comps(until: str) -> list[dict[str, str]]:
            common = {"supported_until_source": "SAMPLE"}
            return [
                {
                    "name": "bidsuite-app",
                    "kind": "image",
                    "image": "built",
                    "version": TAG,
                    "image_digest": app,
                    "supported_until": "2099-12-31",
                    **common,
                },
                {
                    "name": "sample-proxy",
                    "kind": "image",
                    "image": f"{registry}/sample-proxy:2.11",
                    "version": "2.11.0",
                    "image_digest": proxy,
                    "supported_until": until,
                    **common,
                },
                {
                    "name": "django",
                    "kind": "package",
                    "in_image": "bidsuite-app",
                    "version": "6.1.3",
                    "image_digest": app,
                    "supported_until": "2099-12-31",
                    **common,
                },
            ]

        (root / "www").mkdir()
        _write_release(root / "www" / "good", comps("2099-12-31"))
        _write_release(root / "www" / "expired", comps("2020-01-01"))
        handler = functools.partial(
            http.server.SimpleHTTPRequestHandler, directory=str(root / "www")
        )
        https_port = _free_port()
        server = http.server.ThreadingHTTPServer(("0.0.0.0", https_port), handler)  # noqa: S104
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield Env(root, https_port, reg_port)
    finally:
        if server is not None:
            server.shutdown()
        _run("docker", "rm", "-f", reg_name)


AFTER = """
echo ---COSIGN; cat /var/log/sample-cosign.log 2>/dev/null
echo ---STATE; command -v wget || echo NO-WGET; stat -c '%a %n' /etc/bidsuite/release
ls /etc/bidsuite/release/*/ 2>/dev/null; cat /etc/apt/apt.conf.d/20auto-upgrades 2>/dev/null
echo ---IMAGES; docker images --digests --format '{{.Repository}}@{{.Digest}}' 2>/dev/null
"""


def _assert_reached_image_pull(result: subprocess.CompletedProcess[str], version: str) -> None:
    out = result.stdout
    assert result.returncode == 0, out[-4000:] + result.stderr[-4000:]
    assert f"Preflight passed: Ubuntu {version}" in out
    assert re.search(r"Missing base packages: .*curl.*python3-minimal.*gpg.*cosign", out)
    assert "Docker Engine " in out and "with Compose " in out
    assert "OK: every component is supported" in out
    assert (
        "Signature verified: sample-registry.test:" in out and "/sample/bidsuite-app@sha256:" in out
    )
    assert "Pulled bidsuite-app" in out and "Pulled sample-proxy" in out
    assert "Stopped after step: images." in out
    cosign = out.split("---COSIGN", 1)[1].split("---STATE", 1)[0]
    calls = [line for line in cosign.splitlines() if line.strip()]
    assert len(calls) == len(RELEASE_FILES) + 1  # each signed release file, the app image
    for call in calls:
        assert f"--certificate-identity {IDENTITY}" in call
        assert "--certificate-oidc-issuer https://token.actions.githubusercontent.com" in call
        assert "--offline" in call and "--trusted-root /etc/bidsuite/release/" in call
    state = out.split("---STATE", 1)[1]
    assert "NO-WGET" in state and "700 /etc/bidsuite/release" in state
    assert 'APT::Periodic::Unattended-Upgrade "1";' in state
    assert out.count("@sha256:") >= 4


# ---- Container tests --------------------------------------------------------------------
@pytest.fixture(scope="module")
def installed_2604(env: Env) -> Iterator[subprocess.CompletedProcess[str]]:
    name = f"bidsuite-b04-barebones-{os.getpid()}"
    try:
        result = env.run("ubuntu:26.04", post=AFTER, name=name)
        if result.returncode == 0:
            _run("docker", "commit", name, INSTALLED, timeout=600)
        yield result
    finally:
        _run("docker", "rm", "-f", "-v", name, timeout=300)


@needs_docker
def test_barebones_2604_reaches_image_pull(
    installed_2604: subprocess.CompletedProcess[str],
) -> None:
    _assert_reached_image_pull(installed_2604, "26.04")


# ---- Barebones Ubuntu 24.04 (B47b1): Sigstore's cosign package, pinned by SHA-256 -------
COSIGN_DEB = re.compile(
    r"cosign 2\.6\.2 installed from Sigstore's release package cosign_2\.6\.2_(amd64|arm64)\.deb "
    r"\(SHA-256 checked\)\."
)


@pytest.fixture(scope="module")
def installed_2404(env: Env) -> Iterator[subprocess.CompletedProcess[str]]:
    name = f"bidsuite-b04-barebones-2404-{os.getpid()}"
    try:
        post = AFTER + "echo ---DPKG; dpkg-query -W -f='${Status} ${Version}\\n' cosign\n"
        result = env.run("ubuntu:24.04", post=post, name=name)
        if result.returncode == 0:
            _run("docker", "commit", name, INSTALLED_2404, timeout=600)
        yield result
    finally:
        _run("docker", "rm", "-f", "-v", name, timeout=300)


@needs_docker
def test_barebones_2404_reaches_image_pull(
    installed_2404: subprocess.CompletedProcess[str],
) -> None:
    """24.04's archive has no cosign: step 2 installs Sigstore's package after checking its
    SHA-256 (the download is the real release file, so a wrong pin fails here)."""
    _assert_reached_image_pull(installed_2404, "24.04")
    out = installed_2404.stdout
    assert "is not in this Ubuntu release's archive; Sigstore's cosign 2.6.2" in out
    assert COSIGN_DEB.search(out), out[-4000:]
    assert "install ok installed 2.6.2" in out.split("---DPKG", 1)[1]


def _bad_pin(env: Env) -> Path:
    """A stamped installer whose pinned cosign checksums are wrong (SAMPLE zeros)."""
    good = env.installer("good")
    text = re.sub(
        r'(COSIGN_SHA256_(AMD64|ARM64)=")[0-9a-f]{64}"', r'\g<1>' + "0" * 64 + '"',
        good.read_text(encoding="utf-8"),
    )  # fmt: skip
    bad = env.root / "install-bad-cosign-pin.sh"
    bad.write_text(text, encoding="utf-8")
    return bad


@needs_docker
def test_barebones_2404_refuses_cosign_with_another_checksum(env: Env) -> None:
    result = env.run(
        "ubuntu:24.04",
        installer=_bad_pin(env),
        stop_after="packages",
        post="dpkg -s cosign >/dev/null 2>&1 || echo NO-COSIGN; "
        "command -v docker || echo NO-DOCKER",
    )
    assert result.returncode == 1
    assert re.search(r"cosign_2\.6\.2_\w+\.deb has SHA-256 [0-9a-f]{64}, expected 0{64}; "
                     r"it was not installed", result.stderr), result.stderr[-3000:]  # fmt: skip
    assert "NO-COSIGN" in result.stdout and "NO-DOCKER" in result.stdout


RESTART = "rm -f /var/run/docker.pid /run/containerd/containerd.pid /var/log/sample-cosign.log"


@needs_docker
def test_failed_manifest_signature_stops_before_check(
    env: Env, installed_2604: subprocess.CompletedProcess[str]
) -> None:
    if installed_2604.returncode != 0:
        pytest.skip("26.04 install did not succeed")
    result = env.run(
        INSTALLED,
        pre=f"{RESTART}; rm -rf /etc/bidsuite; touch /etc/sample-cosign-fail",
        post="ls -A /etc/bidsuite/release/ 2>/dev/null | grep -q . || echo NO-RELEASE-KEPT",
    )
    assert result.returncode == 1
    assert "signature check failed for release-manifest.json" in result.stderr
    assert "OK: every component" not in result.stdout and "Pulled" not in result.stdout
    assert "NO-RELEASE-KEPT" in result.stdout


@needs_docker
def test_expired_component_stops_install(
    env: Env, installed_2604: subprocess.CompletedProcess[str]
) -> None:
    if installed_2604.returncode != 0:
        pytest.skip("26.04 install did not succeed")
    result = env.run(INSTALLED, release="expired", pre=f"{RESTART}; rm -rf /etc/bidsuite")
    assert result.returncode == 1
    assert "sample-proxy: past its supported-until date 2020-01-01" in result.stderr
    assert "failed the end-of-life check" in result.stderr and "Pulled" not in result.stdout


@needs_docker
def test_expired_component_stops_install_2404(
    env: Env, installed_2404: subprocess.CompletedProcess[str]
) -> None:
    """AT-I2 on 24.04 (B47b1): the same refusal on the installed 24.04 host."""
    if installed_2404.returncode != 0:
        pytest.skip("24.04 install did not succeed")
    result = env.run(INSTALLED_2404, release="expired", pre=f"{RESTART}; rm -rf /etc/bidsuite")
    assert result.returncode == 1
    assert "sample-proxy: past its supported-until date 2020-01-01" in result.stderr
    assert "failed the end-of-life check" in result.stderr and "Pulled" not in result.stdout


@needs_docker
def test_failed_app_image_signature_pulls_nothing(
    env: Env, installed_2604: subprocess.CompletedProcess[str]
) -> None:
    if installed_2604.returncode != 0:
        pytest.skip("26.04 install did not succeed")
    result = env.run(INSTALLED, pre=f"{RESTART}; touch /etc/sample-cosign-fail-image")
    assert result.returncode == 1
    assert "signature check failed for image" in result.stderr
    assert "Pulled bidsuite-app" not in result.stdout


@needs_docker
@pytest.mark.parametrize(
    ("image", "extra", "pre", "message"),
    [
        ("debian:trixie-slim", (), "", "needs Ubuntu Server 26.04 or 24.04 LTS; found debian 13"),
        ("ubuntu:26.04", ("--user=65534",), "", "must run as root"),
        ("ubuntu:26.04", (), "echo no > /etc/sample-ntp", "clock is not synchronized"),
    ],
)
def test_preflight_refuses(
    env: Env, image: str, extra: tuple[str, ...], pre: str, message: str
) -> None:
    result = env.run(image, pre=pre, stop_after="preflight", extra=extra)
    assert result.returncode == 1
    assert message in result.stderr
    assert "Step 2" not in result.stdout


@needs_docker
def test_preflight_refuses_busy_port(env: Env) -> None:
    with socket.socket() as busy:
        try:
            busy.bind(("0.0.0.0", 443))  # noqa: S104
        except OSError:
            pytest.skip("port 443 cannot be bound on this host")
        busy.listen()
        result = env.run("ubuntu:26.04", stop_after="preflight")
    assert result.returncode == 1
    assert "port 443 is already in use" in result.stderr
