#!/usr/bin/env bash
# BidSuite Web installer, part 1 (design 4.2 steps 1-4, 4.5): preflight, host packages
# with Docker Engine from Docker's apt repository, release check, image pull.
# Steps 5-8 (wizard, secrets, start and seed, finish) come in later blocks.
#
# Run the copy attached to a GitHub Release, which the release pipeline stamps with its
# repository, tag and app image (installer/stamp.sh). An unstamped copy refuses to run.
#   curl -fsSL https://github.com/<org>/bidsuite/releases/latest/download/install.sh | sudo bash
# Options: --stop-after preflight|packages|release|images   (default: images)
#
# Never calls wget and never uses Docker's convenience script (design 4.2, CLAUDE.md 3).
# TODO(design): 4.5 "private GitHub repository": downloading release files and pulling
#   ghcr.io packages of a private repository needs a GitHub token; how the installer gets
#   one is not stated. No sign-in is done here.
# shellcheck disable=SC1091  # /etc/os-release is the host's own file, read at run time
set -euo pipefail
umask 077

# ---- Stamped by installer/stamp.sh at release time -------------------------------------
RELEASE_TAG="@RELEASE_TAG@"
RELEASE_BASE_URL="@RELEASE_BASE_URL@"
APP_IMAGE="@APP_IMAGE@"
SIGNER_IDENTITY="@SIGNER_IDENTITY@"
# -----------------------------------------------------------------------------------------
readonly SIGNER_ISSUER="https://token.actions.githubusercontent.com"   # design 4.5
readonly SUPPORTED_VERSIONS="26.04 24.04"                               # design 4.2
readonly SUPPORTED_ARCHES="amd64 arm64"                                 # design 4.1
# Base packages the installer needs (design 4.2 names CA certificates, curl, tzdata;
# python3-minimal runs release_manifest.py check; gpg checks Docker's key; cosign is
# Ubuntu's own package, 2.6.2 on 26.04 when checked 2026-11-26).
readonly BASE_PACKAGES="ca-certificates curl tzdata python3-minimal gpg cosign unattended-upgrades"
# Conflicting unofficial packages, from docs.docker.com/engine/install/ubuntu (2026-11-26).
readonly CONFLICTING="docker.io docker-compose docker-compose-v2 docker-doc docker-buildx podman-docker containerd runc"
readonly DOCKER_PACKAGES="docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin"
readonly DOCKER_REPO="https://download.docker.com/linux/ubuntu"
# Primary key fingerprint of https://download.docker.com/linux/ubuntu/gpg as served on
# 2026-11-26. Docker's install page publishes no fingerprint: Not verified against an
# independent source; a person confirms it at review.
readonly DOCKER_KEY_FPR="9DC858229FC7DD38854AE2D88D81803C0EBFCD88"  # pragma: allowlist secret (public key fingerprint)
readonly RELEASE_DIR="/etc/bidsuite/release"   # decided by the design owner, 2026-11-26 (B04 plan)
readonly STEPS="preflight packages release images"

STOP_AFTER="images"
MISSING_PACKAGES=""
WORK_DIR=""
trap '[[ -z "$WORK_DIR" ]] || rm -rf "$WORK_DIR"' EXIT

say()  { printf '%s\n' "$*"; }
step() { printf '\n== Step %s\n' "$*"; }
die()  { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }

parse_args() {
  while (($#)); do
    case "$1" in
      --stop-after)
        [[ $# -ge 2 && " $STEPS " == *" $2 "* ]] || die "--stop-after needs one of: $STEPS"
        STOP_AFTER="$2"; shift 2 ;;
      -h|--help) sed -n '2,12p' "$0" 2>/dev/null || true; exit 0 ;;
      *) die "unknown option: $1" ;;
    esac
  done
}

check_stamped() {
  local v
  for v in "$RELEASE_TAG" "$RELEASE_BASE_URL" "$APP_IMAGE" "$SIGNER_IDENTITY"; do
    [[ "$v" != @*@ ]] || die "this copy of install.sh was not stamped by the release pipeline; use the install.sh attached to a GitHub Release"
  done
}

package_installed() {
  [[ "$(dpkg-query -W -f='${Status}' "$1" 2>/dev/null || true)" == "install ok installed" ]]
}

# Is a TCP port listening? Reads /proc so it needs neither ss nor netstat.
port_in_use() {
  local hex f
  hex=$(printf '%04X' "$1")
  for f in /proc/net/tcp /proc/net/tcp6; do
    [[ -r "$f" ]] || continue
    if awk -v p=":$hex" 'NR > 1 && $4 == "0A" && substr($2, length($2) - 4) == p { found = 1 } END { exit !found }' "$f"; then
      return 0
    fi
  done
  return 1
}

# ---- Step 1 ------------------------------------------------------------------------------
preflight() {
  step "1 of 4: Preflight (design 4.2 step 1)"
  local problems=() id="" version="" arch="" p
  if [[ "$(id -u)" != 0 ]]; then problems+=("must run as root (use sudo)"); fi
  if [[ -r /etc/os-release ]]; then
    id=$(. /etc/os-release && printf '%s' "${ID:-}")
    version=$(. /etc/os-release && printf '%s' "${VERSION_ID:-}")
  fi
  # TODO(design): 4.2 "Ubuntu Server": no reliable test separates Server from other
  #   Ubuntu flavours; only ID and VERSION_ID are checked.
  if [[ "$id" != ubuntu || " $SUPPORTED_VERSIONS " != *" $version "* ]]; then
    problems+=("needs Ubuntu Server 26.04 or 24.04 LTS; found ${id:-unknown} ${version:-unknown}")
  fi
  arch=$(dpkg --print-architecture 2>/dev/null || true)
  if [[ " $SUPPORTED_ARCHES " != *" $arch "* ]]; then
    problems+=("needs amd64 or arm64; found ${arch:-unknown}")
  fi
  for p in 80 443; do
    if port_in_use "$p"; then problems+=("port $p is already in use"); fi
  done
  if ! command -v timedatectl >/dev/null 2>&1; then
    problems+=("time sync is Unknown: timedatectl not found")
  elif [[ "$(timedatectl show --property=NTPSynchronized --value 2>/dev/null || true)" != yes ]]; then
    problems+=("the system clock is not synchronized (timedatectl NTPSynchronized is not yes)")
  fi
  # TODO(design): 4.2 "disk and memory (minimum sizes Unknown until load-tested)": reported only.
  say "Disk free on /: $(df -Pk / | awk 'NR == 2 { printf "%.1f GiB", $4 / 1048576 }')"
  say "Memory: $(awk '/^MemTotal:/ { printf "%.1f GiB", $2 / 1048576 }' /proc/meminfo)"
  say "Minimum disk and memory: Unknown (design 4.2); not checked."
  for p in $BASE_PACKAGES; do
    package_installed "$p" || MISSING_PACKAGES+="$p "
  done
  say "Missing base packages: ${MISSING_PACKAGES:-none}"
  if ((${#problems[@]})); then
    printf 'Preflight failed:\n' >&2
    printf '  - %s\n' "${problems[@]}" >&2
    exit 1
  fi
  say "Preflight passed: Ubuntu $version on $arch."
}

# ---- Step 2 ------------------------------------------------------------------------------
apt_get() {
  DEBIAN_FRONTEND=noninteractive apt-get -y -q \
    -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold "$@"
}

host_packages() {
  step "2 of 4: Host packages and Docker Engine (design 4.2 step 2)"
  local p remove=() codename arch tmp fpr
  apt_get update
  # Ubuntu 24.04's archive has no cosign package (checked 2026-11-26); stop before
  # changing anything rather than fetch an unpinned binary.
  if [[ " $MISSING_PACKAGES " == *" cosign "* ]] && ! apt-cache show cosign >/dev/null 2>&1; then
    # TODO(design): 4.2 accepts 24.04 and 4.5 requires cosign verify, but where the
    #   installer gets cosign when the Ubuntu archive has none is not stated.
    die "cosign is not in this Ubuntu release's archive; the source of cosign here is not decided (design 4.5). Nothing was changed."
  fi
  apt_get upgrade                       # design 4.2: "all updates applied"
  if [[ -n "$MISSING_PACKAGES" ]]; then
    # shellcheck disable=SC2086  # word splitting of the package list is intended
    apt_get install --no-install-recommends $MISSING_PACKAGES
  fi
  # Unattended security upgrades: Ubuntu's own periodic switch (the default
  # unattended-upgrades configuration takes the security pocket).
  printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' \
    > /etc/apt/apt.conf.d/20auto-upgrades
  chmod 0644 /etc/apt/apt.conf.d/20auto-upgrades
  for p in $CONFLICTING; do
    if package_installed "$p"; then remove+=("$p"); fi
  done
  if ((${#remove[@]})); then say "Removing conflicting packages: ${remove[*]}"; apt_get remove "${remove[@]}"; fi

  install -d -m 0755 /etc/apt/keyrings
  tmp=$(mktemp -d)
  curl -fsSL --proto '=https' --tlsv1.2 "$DOCKER_REPO/gpg" -o "$tmp/docker.asc"
  fpr=$(GNUPGHOME="$tmp" gpg --batch --show-keys --with-colons "$tmp/docker.asc" 2>/dev/null |
        awk -F: '/^fpr:/ { print $10; exit }')
  [[ "$fpr" == "$DOCKER_KEY_FPR" ]] || { rm -rf "$tmp"; die "Docker's apt key has fingerprint ${fpr:-none}, expected $DOCKER_KEY_FPR"; }
  install -m 0644 "$tmp/docker.asc" /etc/apt/keyrings/docker.asc
  rm -rf "$tmp"
  codename=$(. /etc/os-release && printf '%s' "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
  arch=$(dpkg --print-architecture)
  printf 'Types: deb\nURIs: %s\nSuites: %s\nComponents: stable\nArchitectures: %s\nSigned-By: /etc/apt/keyrings/docker.asc\n' \
    "$DOCKER_REPO" "$codename" "$arch" > /etc/apt/sources.list.d/docker.sources
  chmod 0644 /etc/apt/sources.list.d/docker.sources
  apt_get update
  # shellcheck disable=SC2086
  apt_get install $DOCKER_PACKAGES
  systemctl enable --now docker
  for _ in $(seq 1 60); do
    if docker info >/dev/null 2>&1; then break; fi
    sleep 1
  done
  docker info >/dev/null 2>&1 || die "Docker Engine did not start"
  say "Docker Engine $(docker version --format '{{.Server.Version}}') with Compose $(docker compose version --short)."
}

# ---- Step 3 ------------------------------------------------------------------------------
fetch() {  # fetch NAME DEST_DIR
  curl -fsSL --proto '=https' --tlsv1.2 --retry 3 "$RELEASE_BASE_URL/$1" -o "$2/$1" ||
    die "could not download $RELEASE_BASE_URL/$1"
}

verify_blob() {  # verify_blob DIR FILE
  cosign verify-blob --offline --new-bundle-format \
    --trusted-root "$1/sigstore-trusted-root.json" \
    --bundle "$1/$2.sigstore.json" \
    --certificate-identity "$SIGNER_IDENTITY" \
    --certificate-oidc-issuer "$SIGNER_ISSUER" \
    "$1/$2" || die "signature check failed for $2; nothing was installed from this release"
}

release_check() {
  step "3 of 4: Release check for $RELEASE_TAG (design 4.2 step 3, 4.5)"
  local work f dest="$RELEASE_DIR/$RELEASE_TAG"
  install -d -m 0700 /etc/bidsuite "$RELEASE_DIR"
  work=$(mktemp -d "$RELEASE_DIR/.download.XXXXXX")
  WORK_DIR="$work"   # removed on exit if any check stops the install
  # TODO(design): 4.5 ships the trusted root in the same release it verifies; pinning
  #   its hash outside the release is not decided.
  for f in release-manifest.json release-manifest.json.sigstore.json \
           release_manifest.py release_manifest.py.sigstore.json sigstore-trusted-root.json; do
    fetch "$f" "$work"
  done
  verify_blob "$work" release-manifest.json
  verify_blob "$work" release_manifest.py
  python3 -I "$work/release_manifest.py" check "$work/release-manifest.json" ||
    die "the release manifest failed the end-of-life check (design 4.3); nothing was installed"
  rm -rf "$dest"
  mv "$work" "$dest"
  WORK_DIR=""
  say "Verified release files kept in $dest"
}

# ---- Step 4 ------------------------------------------------------------------------------
image_refs() {  # prints NAME REF@DIGEST for every image in the verified manifest
  python3 -I - "$1" "$APP_IMAGE" <<'PY'
import json, re, sys
manifest, app_image = json.load(open(sys.argv[1], encoding="utf-8")), sys.argv[2]
ref_re = re.compile(r"^[a-z0-9][a-z0-9._/:-]*$")
for comp in manifest["components"]:
    if comp.get("kind") != "image":
        continue
    image = app_image if comp.get("image") == "built" else str(comp.get("image", ""))
    last = image.rsplit("/", 1)
    if ":" in last[-1]:  # drop the tag; the digest pins the image
        image = image[: len(image) - len(last[-1]) + last[-1].index(":")]
    digest = str(comp.get("image_digest", ""))
    if not ref_re.match(image) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        sys.exit(f"bad image reference in manifest: {comp.get('name')}")
    print(comp["name"], f"{image}@{digest}")
PY
}

images() {
  step "4 of 4: Images by digest (design 4.2 step 4)"
  local dir="$RELEASE_DIR/$RELEASE_TAG" refs name ref
  refs=$(image_refs "$dir/release-manifest.json") || die "could not read image references"
  while read -r name ref; do
    if [[ "$ref" == "$APP_IMAGE@"* ]]; then
      # Only BidSuite's image is signed; third-party images are pinned by digest in the
      # signed manifest (decided 2026-11-26, B03 plan).
      cosign verify --offline --new-bundle-format \
        --trusted-root "$dir/sigstore-trusted-root.json" \
        --certificate-identity "$SIGNER_IDENTITY" \
        --certificate-oidc-issuer "$SIGNER_ISSUER" \
        "$ref" >/dev/null || die "signature check failed for image $ref"
      say "Signature verified: $ref"
    fi
    docker pull -q "$ref" >/dev/null || die "could not pull $ref"
    say "Pulled $name: $ref"
  done <<< "$refs"
}

main() {
  parse_args "$@"
  check_stamped
  local s
  for s in $STEPS; do
    case "$s" in
      preflight) preflight ;;
      packages) host_packages ;;
      release) release_check ;;
      images) images ;;
    esac
    if [[ "$s" == "$STOP_AFTER" ]]; then
      say ""
      say "Stopped after step: $s."
      [[ "$s" == images ]] && say "Steps 5 to 8 (wizard, secrets, start and seed, finish) are not built yet."
      exit 0
    fi
  done
}

main "$@"
