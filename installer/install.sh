#!/usr/bin/env bash
# BidSuite Web installer (design 4.2, 4.5). Part 1 (B04): preflight, host packages with
# Docker Engine from Docker's apt repository, release check, image pull. Part 2a (B05a):
# configuration wizard (or --answers FILE) and secrets. Part 2b (B05b): start, migrations,
# seed, first Administrator, break-glass accounts, install log. Part 3 (B06a): step 8, finish.
# Part 4 (B06b): update mode. On a host that already has BidSuite (/etc/bidsuite/installed-release)
# this script updates it to its own release instead (B06b plan Q1-Q9): release check first, so a
# refused release changes nothing; packages; images; a backup with the installed bidsuite command;
# settings rewritten from the kept answers (no wizard, no step 6); migrations; start; finish. A
# failure after the backup puts the saved settings back and restores the backup (Q5).
#
# Run the copy attached to a GitHub Release, which the release pipeline stamps with its
# repository, tag and app image (installer/stamp.sh). An unstamped copy refuses to run.
#   curl -fsSL https://github.com/<org>/bidsuite/releases/latest/download/install.sh | sudo bash
# Options: --stop-after preflight|packages|release|images|config|secrets|start|finish
#          (default: finish; not in update mode)
#          --answers FILE   unattended install: flat 'key: value' answers (installer/answers.py;
#                           not in update mode: the installed answers are kept)
#          --github-token-file FILE   private repository (B90): a token that can read the
#                           repository's release files (fine-grained, Contents: Read-only)
#          --ghcr-token-file FILE     private images: a classic token with read:packages only
#                           (GitHub Packages takes classic tokens only); not needed when
#                           the images are public
#          --ghcr-user NAME           the GitHub user the image token belongs to
#          Without the options, a run on a terminal asks for the tokens when a download is
#          refused. They are kept in /etc/bidsuite/secrets (root 0400) for bidsuite update.
#
# Never calls wget and never uses Docker's convenience script (design 4.2, CLAUDE.md 3).
# B90: a private repository's release files come through the GitHub REST API with a token, and
#   its images from ghcr.io after a docker login with a token, in a temporary DOCKER_CONFIG.
#   TODO(design): 4.5 does not say how the installer gets a token (B90 plan Q1).
# shellcheck disable=SC1091  # /etc/os-release is the host's own file, read at run time
set -euo pipefail
umask 077

# ---- Stamped by installer/stamp.sh at release time -------------------------------------
RELEASE_TAG="@RELEASE_TAG@"
RELEASE_BASE_URL="@RELEASE_BASE_URL@"
RELEASE_LATEST_URL="@RELEASE_LATEST_URL@"   # where bidsuite update looks for the newest release
APP_IMAGE="@APP_IMAGE@"
SIGNER_IDENTITY="@SIGNER_IDENTITY@"
# -----------------------------------------------------------------------------------------
readonly SIGNER_ISSUER="https://token.actions.githubusercontent.com"   # design 4.5
readonly SUPPORTED_VERSIONS="26.04 24.04"                               # design 4.2
readonly SUPPORTED_ARCHES="amd64 arm64"                                 # design 4.1
# Base packages the installer needs (design 4.2 names CA certificates, curl, tzdata;
# python3-minimal runs release_manifest.py check; gpg checks Docker's key; cosign is
# Ubuntu's own package, 2.6.2 on 26.04 when checked 2026-11-26 (Sigstore's on 24.04, below);
# age encrypts backups, B06 plan Q3: 1.2.1 on 26.04 and 1.1.1 on 24.04 when checked 2026-11-28).
readonly BASE_PACKAGES="ca-certificates curl tzdata python3-minimal gpg cosign unattended-upgrades age"
# Where Ubuntu's archive has no cosign (24.04), step 2 installs Sigstore's own cosign release
# package instead, pinned by SHA-256 (decided by Bill, 2026-12-17; B47b1). Same version as
# Ubuntu 26.04's package. The checksums are copied from that release's cosign_checksums.txt,
# read 2026-12-17 on a GitHub Actions runner, which computed the same values from the
# downloaded .deb files; not verified against a source outside that release.
readonly COSIGN_VERSION="2.6.2"
readonly COSIGN_URL="https://github.com/sigstore/cosign/releases/download/v$COSIGN_VERSION"
readonly COSIGN_SHA256_AMD64="9b0b70c5f79d266da9e2c33ca4de3094ca85e60c8e403b575a5c40f3ba54eb21"  # pragma: allowlist secret (public checksum)
readonly COSIGN_SHA256_ARM64="d854e2f2ac50f1f4d13b47be686b7e05e02122886399f50eaeafdc00a5733327"  # pragma: allowlist secret (public checksum)
# Conflicting unofficial packages, from docs.docker.com/engine/install/ubuntu (2026-11-26).
readonly CONFLICTING="docker.io docker-compose docker-compose-v2 docker-doc docker-buildx podman-docker containerd runc"
readonly DOCKER_PACKAGES="docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin"
readonly DOCKER_REPO="https://download.docker.com/linux/ubuntu"
# Primary key fingerprint of https://download.docker.com/linux/ubuntu/gpg as served on
# 2026-11-26. Docker's install page publishes no fingerprint: Not verified against an
# independent source; a person confirms it at review.
readonly DOCKER_KEY_FPR="9DC858229FC7DD38854AE2D88D81803C0EBFCD88"  # pragma: allowlist secret (public key fingerprint)
readonly RELEASE_DIR="/etc/bidsuite/release"   # decided by the design owner, 2026-11-26 (B04 plan)
readonly STEPS="preflight packages release images config secrets start finish"
# Steps 5-6 (B05a, design owner 2026-11-27, B05 plan Q4/Q5): settings and secrets on the host.
readonly CONFIG_DIR="/etc/bidsuite"
readonly SECRETS_DIR="$CONFIG_DIR/secrets"   # 0700 root; each file 0400, owned by its reader
readonly DEPLOY_DIR="$CONFIG_DIR/deploy"     # compose.yaml and Caddyfile from the release
readonly TLS_DIR="$CONFIG_DIR/tls"           # certificate files for the proxy (TLS mode)
readonly APP_UID=10001   # the app image's user (Dockerfile)
readonly DB_UID=999      # postgres:18's postgres user (checked 2026-11-27)
# Signed release files checked in step 3 (answers.py, compose.yaml, Caddyfile: B05a;
# bidsuite.sh, the bidsuite command: B06a).
readonly RELEASE_FILES="release-manifest.json release_manifest.py answers.py compose.yaml Caddyfile bidsuite.sh"
# Step 7 (B05b, design owner 2026-11-27/28, B05 plan Q10/Q14/Q15 and B05b plan Q1-Q5).
readonly LOG_DIR="/var/log/bidsuite"
readonly INSTALL_LOG="$LOG_DIR/install.log"            # 0600 (Q15)
readonly SETUP_LOG="$LOG_DIR/setup.log"                # 0600: migration and seed output (B114)
readonly DPKG_BEFORE="$LOG_DIR/dpkg-before.list"       # written once, before step 2 changes anything
readonly DPKG_AFTER="$LOG_DIR/dpkg-after.list"         # written at the end of step 2
readonly DATA_DIR="/srv/bidsuite"                      # files, backups, db (compose.yaml)
readonly BREAK_GLASS="break-glass-1 break-glass-2"     # fixed names (B05b plan Q1)
readonly IMAGE_KEYS="BIDSUITE_IMAGE_APP BIDSUITE_IMAGE_PROXY BIDSUITE_IMAGE_DB BIDSUITE_IMAGE_SCAN"
# Step 8 (B06a, design owner 2026-11-28, B06 plan Q10-Q12).
readonly COMMAND="/usr/local/sbin/bidsuite"
readonly UNIT="/etc/systemd/system/bidsuite.service"
readonly BACKUP_UNIT="/etc/systemd/system/bidsuite-backup"   # .service and .timer (B89)
readonly SERVICES="proxy web worker db scan"
# Update mode (B06b, design owner 2026-11-28, B06b plan Q1-Q9).
readonly INSTALLED="$CONFIG_DIR/installed-release"
readonly SOURCE="$CONFIG_DIR/release-source"   # LATEST_URL and SIGNER_RE, read by bidsuite update
readonly UPDATE_STEPS="preflight release packages images config start finish"   # Q4, Q6

STOP_AFTER="finish"
STOP_GIVEN=""
ANSWERS_FILE=""
IMAGE_ARGS=()
MISSING_PACKAGES=""
COSIGN_FROM_SIGSTORE=""   # set in step 2 when the Ubuntu archive has no cosign (24.04)
WORK_DIR=""
UPDATE_FROM=""     # the installed release tag in update mode
UPDATE_BACKUP=""   # set once the pre-update backup exists and web/worker are stopped (Q5)
SAVED=""           # the settings saved before an update rewrote them
TAKEN_BACKUP=""    # the pre-update backup, for the update log once the rollback is off
GH_TOKEN_FILE=""   # B90: --github-token-file, or the one kept from the install
GHCR_TOKEN_FILE="" # B90: --ghcr-token-file (default: GH_TOKEN_FILE)
GHCR_USER=""       # B90: --ghcr-user
AUTH_DIR=""        # B90: 0700 temporary folder for request headers and DOCKER_CONFIG
TOKENS_TYPED=""    # B90: 1 when a token was typed at the prompt, not given as a file

on_exit() {
  local rc=$?
  [[ -z "$WORK_DIR" ]] || rm -rf "$WORK_DIR"
  [[ -z "$AUTH_DIR" ]] || rm -rf "$AUTH_DIR"
  if ((rc != 0)) && [[ -n "$UPDATE_BACKUP" ]]; then roll_back; fi
  exit "$rc"
}
trap on_exit EXIT

say()  { printf '%s\n' "$*"; }
step() { printf '\n== Step %s\n' "$*"; }
die()  { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }

parse_args() {
  while (($#)); do
    case "$1" in
      --stop-after)
        [[ $# -ge 2 && " $STEPS " == *" $2 "* ]] || die "--stop-after needs one of: $STEPS"
        STOP_AFTER="$2"; STOP_GIVEN=1; shift 2 ;;
      --answers)
        [[ $# -ge 2 && -f "$2" && -r "$2" ]] || die "--answers needs a readable answers file"
        ANSWERS_FILE=$(realpath "$2"); shift 2 ;;
      --github-token-file|--ghcr-token-file)
        [[ $# -ge 2 && -f "$2" && -r "$2" ]] || die "$1 needs a readable file"
        if [[ "$1" == --github-token-file ]]; then GH_TOKEN_FILE=$(realpath "$2"); else GHCR_TOKEN_FILE=$(realpath "$2"); fi
        shift 2 ;;
      --ghcr-user)
        [[ $# -ge 2 && "$2" =~ ^[A-Za-z0-9-]{1,39}$ ]] || die "--ghcr-user needs a GitHub user name"
        GHCR_USER="$2"; shift 2 ;;
      -h|--help) sed -n '2,26p' "$0" 2>/dev/null || true; exit 0 ;;
      *) die "unknown option: $1" ;;
    esac
  done
}

check_stamped() {
  local v
  for v in "$RELEASE_TAG" "$RELEASE_BASE_URL" "$RELEASE_LATEST_URL" "$APP_IMAGE" "$SIGNER_IDENTITY"; do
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
  step "1 of 8: Preflight (design 4.2 step 1)"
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
  if [[ -n "$UPDATE_FROM" ]]; then   # Q2: the running BidSuite proxy holds them
    say "Ports 80/443: not checked (update of the running BidSuite $UPDATE_FROM)."
  else
    for p in 80 443; do
      if port_in_use "$p"; then problems+=("port $p is already in use"); fi
    done
  fi
  if ! command -v timedatectl >/dev/null 2>&1; then
    problems+=("time sync is Unknown: timedatectl not found")
  elif [[ "$(timedatectl show --property=NTPSynchronized --value 2>/dev/null || true)" != yes ]]; then
    problems+=("the system clock is not synchronized (timedatectl NTPSynchronized is not yes)")
  fi
  # TODO(design): 4.2 "disk and memory (minimum sizes Unknown until load-tested)": reported only.
  say "Disk free on /: $(df -Pk / | awk 'NR == 2 { printf "%.1f GiB", $4 / 1048576 }')"
  say "Memory: $(awk '/^MemTotal:/ { printf "%.1f GiB", $2 / 1048576 }' /proc/meminfo)"
  say "Minimum disk and memory: Unknown (design 4.2); not checked."
  # B112: a warning only, never a refusal, while the design leaves the minimum Unknown.
  # Seen 2026-12-18: on a 1.9 GiB host the host stopped responding once the five containers
  # started (the scan container loads its virus signatures into memory). 4 GiB is a working
  # guess, Not verified. TODO(design): 4.2 minimum memory.
  if (( $(awk '/^MemTotal:/ { print int($2 / 1024) }' /proc/meminfo) < 3800 )); then
    say "WARNING: less than 4 GiB of memory. A 1.9 GiB test host stopped responding after start-up; 4 GiB or more is suggested (Not verified)."
  fi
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

dpkg_list() { dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' | awk '$1 == "ii" { print $2 }' | sort -u; }

# Sigstore's cosign .deb for this host, refused unless its SHA-256 is the pinned one (B47b1).
sigstore_cosign() {
  local arch want deb tmp sum
  arch=$(dpkg --print-architecture)
  case "$arch" in
    amd64) want="$COSIGN_SHA256_AMD64" ;;
    arm64) want="$COSIGN_SHA256_ARM64" ;;
    *) die "no pinned cosign package for $arch" ;;
  esac
  [[ "$want" =~ ^[0-9a-f]{64}$ ]] || die "this install.sh has no pinned SHA-256 for Sigstore's cosign package"
  deb="cosign_${COSIGN_VERSION}_${arch}.deb"
  tmp=$(mktemp -d)
  curl -fsSL --proto '=https' --tlsv1.2 --retry 3 "$COSIGN_URL/$deb" -o "$tmp/$deb" ||
    { rm -rf "$tmp"; die "could not download $COSIGN_URL/$deb"; }
  sum=$(sha256sum "$tmp/$deb" | awk '{ print $1 }')
  if [[ "$sum" != "$want" ]]; then
    rm -rf "$tmp"
    die "Sigstore's $deb has SHA-256 $sum, expected $want; it was not installed"
  fi
  DEBIAN_FRONTEND=noninteractive dpkg -i "$tmp/$deb" || { rm -rf "$tmp"; die "could not install $deb"; }
  rm -rf "$tmp"
  say "cosign $COSIGN_VERSION installed from Sigstore's release package $deb (SHA-256 checked)."
}

host_packages() {
  step "2 of 8: Host packages and Docker Engine (design 4.2 step 2)"
  local p remove=() codename arch tmp fpr
  apt_get update
  # Ubuntu 24.04's archive has no cosign package (checked 2026-11-26): take Sigstore's
  # release package, pinned by SHA-256, once curl is installed (B47b1).
  if [[ " $MISSING_PACKAGES " == *" cosign "* ]] && ! apt-cache show cosign >/dev/null 2>&1; then
    COSIGN_FROM_SIGSTORE=1
    # shellcheck disable=SC2086  # word splitting of the package list is intended
    MISSING_PACKAGES=$(printf '%s\n' $MISSING_PACKAGES | grep -vx cosign | tr '\n' ' ' || true)
    say "cosign is not in this Ubuntu release's archive; Sigstore's cosign $COSIGN_VERSION package is used instead."
  fi
  install -d -m 0700 "$LOG_DIR"
  # Q15: the package state before the installer changed anything (kept across reruns).
  [[ -e "$DPKG_BEFORE" ]] || dpkg_list > "$DPKG_BEFORE"
  apt_get upgrade                       # design 4.2: "all updates applied"
  if [[ -n "$MISSING_PACKAGES" ]]; then
    # shellcheck disable=SC2086  # word splitting of the package list is intended
    apt_get install --no-install-recommends $MISSING_PACKAGES
  fi
  [[ -z "$COSIGN_FROM_SIGSTORE" ]] || sigstore_cosign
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
  # Where another Docker package was removed first, its socket and service can be left failed,
  # and docker.service then refuses to start ("no sockets found via socket activation").
  # Clear the failed state and start the socket before the service (B112, Killercoda 24.04).
  systemctl daemon-reload
  systemctl reset-failed docker.socket docker.service 2>/dev/null || true
  systemctl enable --now docker.socket
  systemctl enable --now docker
  for _ in $(seq 1 60); do
    if docker info >/dev/null 2>&1; then break; fi
    sleep 1
  done
  docker info >/dev/null 2>&1 || die "Docker Engine did not start"
  say "Docker Engine $(docker version --format '{{.Server.Version}}') with Compose $(docker compose version --short)."
  dpkg_list > "$DPKG_AFTER"
}

# ---- Step 3 ------------------------------------------------------------------------------
# ---- B90: private repository -----------------------------------------------------------------
GITHUB_RELEASE_RE='^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/releases/download/([A-Za-z0-9_.+-]+)$'

auth_dir() {
  [[ -n "$AUTH_DIR" ]] || AUTH_DIR=$(mktemp -d)
  chmod 0700 "$AUTH_DIR"
}

read_token() {  # read_token FILE: the token, checked; the file may end in a newline
  local t
  t=$(head -c 400 "$1" | tr -d '\r\n')
  [[ "$t" =~ ^[A-Za-z0-9_]{20,255}$ ]] || die "the token in $1 does not look like a GitHub token"
  printf '%s' "$t"
}

can_ask() {  # a terminal to ask on, and nothing that says the run is unattended
  [[ -z "$ANSWERS_FILE$UPDATE_FROM" ]] && { : > /dev/tty; } 2>/dev/null
}

ask_github_token() {  # on a terminal: the token for the release files; never echoed
  local t
  can_ask || die "the release download was refused: for a private repository give --github-token-file FILE (and --ghcr-token-file FILE, --ghcr-user NAME for private images)"
  auth_dir
  say "The release download was refused: the repository may be private."
  printf 'GitHub token that can read the release files (fine-grained, Contents: Read-only): ' > /dev/tty
  read -rs t < /dev/tty; printf '\n' > /dev/tty
  printf '%s\n' "$t" > "$AUTH_DIR/github_token"; GH_TOKEN_FILE="$AUTH_DIR/github_token"
  TOKENS_TYPED=1
}

ask_ghcr_token() {  # on a terminal: the classic read:packages token and its user, for images
  local t
  can_ask || die "ghcr.io refused the image pull: for private images give --ghcr-token-file FILE and --ghcr-user NAME"
  auth_dir
  printf 'Classic GitHub token with read:packages only, for the images: ' > /dev/tty
  read -rs t < /dev/tty; printf '\n' > /dev/tty
  printf '%s\n' "$t" > "$AUTH_DIR/ghcr_token"; GHCR_TOKEN_FILE="$AUTH_DIR/ghcr_token"
  if [[ -z "$GHCR_USER" ]]; then
    printf 'GitHub user name of that token: ' > /dev/tty
    read -r GHCR_USER < /dev/tty
  fi
  TOKENS_TYPED=1
}

check_ghcr_user() {
  [[ "$GHCR_USER" =~ ^[A-Za-z0-9][A-Za-z0-9-]{0,38}$ ]] || die "the image token's user name is not a GitHub user name"
}

kept_tokens() {  # update mode: the tokens kept by the install, unless given again
  [[ -n "$GH_TOKEN_FILE" || ! -r "$SECRETS_DIR/github_token" ]] || GH_TOKEN_FILE="$SECRETS_DIR/github_token"
  [[ -n "$GHCR_TOKEN_FILE" || ! -r "$SECRETS_DIR/ghcr_token" ]] || GHCR_TOKEN_FILE="$SECRETS_DIR/ghcr_token"
  [[ -n "$GHCR_USER" || ! -r "$SECRETS_DIR/ghcr_user" ]] || GHCR_USER=$(head -n 1 "$SECRETS_DIR/ghcr_user")
  [[ -z "$GHCR_USER" ]] || check_ghcr_user
}

keep_one() {  # keep_one NAME VALUE: a root 0400 file in the secrets folder, replaced whole
  if ! { printf '%s\n' "$2" > "$SECRETS_DIR/$1.new" && chmod 0400 "$SECRETS_DIR/$1.new" &&
    mv -f "$SECRETS_DIR/$1.new" "$SECRETS_DIR/$1"; }; then
    die "could not keep the $1"
  fi
}

keep_tokens() {  # finish: keep the tokens for bidsuite update (root 0400)
  local tok kept=""
  if [[ -n "$GH_TOKEN_FILE" && "$GH_TOKEN_FILE" != "$SECRETS_DIR/github_token" ]]; then
    tok=$(read_token "$GH_TOKEN_FILE") || exit 1
    keep_one github_token "$tok"; kept=1
  fi
  if [[ -n "$GHCR_TOKEN_FILE" && "$GHCR_TOKEN_FILE" != "$SECRETS_DIR/ghcr_token" ]]; then
    tok=$(read_token "$GHCR_TOKEN_FILE") || exit 1
    keep_one ghcr_token "$tok"; kept=1
  fi
  [[ -z "$GHCR_USER" ]] || keep_one ghcr_user "$GHCR_USER"
  [[ -n "$kept" ]] || return 0
  say "GitHub tokens kept in $SECRETS_DIR (root only) for bidsuite update."
  [[ -n "$TOKENS_TYPED" ]] || say "You can now delete the token files you gave the installer."
}

api_fetch() {  # api_fetch NAME DEST_DIR: a release asset through the REST API with the token
  local owner repo tag id tok
  [[ "$RELEASE_BASE_URL" =~ $GITHUB_RELEASE_RE ]] || die "a token works only for a github.com release"
  owner=${BASH_REMATCH[1]} repo=${BASH_REMATCH[2]} tag=${BASH_REMATCH[3]}
  auth_dir
  tok=$(read_token "$GH_TOKEN_FILE") || exit 1
  # The token goes in a header file, never on a command line.
  printf 'Authorization: Bearer %s\nX-GitHub-Api-Version: 2022-11-28\n' "$tok" > "$AUTH_DIR/headers"
  if [[ ! -s "$AUTH_DIR/release.json" ]]; then
    curl -fsSL --proto '=https' --tlsv1.2 --retry 3 -H @"$AUTH_DIR/headers" \
      -H 'Accept: application/vnd.github+json' \
      "https://api.github.com/repos/$owner/$repo/releases/tags/$tag" -o "$AUTH_DIR/release.json" ||
      die "GitHub refused the token for release $tag of $owner/$repo (a fine-grained token may have expired; give a new one with --github-token-file)"
  fi
  id=$(python3 -I -c 'import json, sys
for a in json.load(open(sys.argv[1], encoding="utf-8")).get("assets", []):
    if a.get("name") == sys.argv[2] and isinstance(a.get("id"), int): print(a["id"])' "$AUTH_DIR/release.json" "$1")
  [[ "$id" =~ ^[0-9]+$ ]] || die "release $tag has no file named $1"
  curl -fsSL --proto '=https' --tlsv1.2 --retry 3 -H @"$AUTH_DIR/headers" \
    -H 'Accept: application/octet-stream' \
    "https://api.github.com/repos/$owner/$repo/releases/assets/$id" -o "$2/$1" ||
    die "could not download $1 from release $tag"
}

ghcr_login() {  # before pulls: sign in to ghcr.io in a temporary DOCKER_CONFIG
  local tok
  [[ -n "$GHCR_TOKEN_FILE" ]] || return 0
  [[ -n "$GHCR_USER" ]] || die "give --ghcr-user NAME, the GitHub user the image token belongs to"
  check_ghcr_user
  tok=$(read_token "$GHCR_TOKEN_FILE") || exit 1
  auth_dir
  # Keep root's own Docker sign-ins (Docker Hub limits) by starting from a copy of them.
  install -d -m 0700 "$AUTH_DIR/docker"
  [[ ! -r "${HOME:-/root}/.docker/config.json" ]] ||
    install -m 0600 "${HOME:-/root}/.docker/config.json" "$AUTH_DIR/docker/config.json"
  export DOCKER_CONFIG="$AUTH_DIR/docker"
  printf '%s' "$tok" | docker login ghcr.io --username="$GHCR_USER" --password-stdin >/dev/null ||
    die "ghcr.io refused the image token (a classic token with read:packages is needed)"
}

ghcr_logout() {  # after pulls: the image token leaves the disk as soon as it is not needed
  [[ -n "${DOCKER_CONFIG:-}" ]] || return 0
  docker logout ghcr.io >/dev/null 2>&1 || true
  rm -rf "$DOCKER_CONFIG"
  unset DOCKER_CONFIG
}

pull() {  # pull REF: a private ghcr.io image asks for the image token once, then retries
  docker pull -q "$1" >/dev/null && return 0
  [[ "$1" == ghcr.io/* && -z "$GHCR_TOKEN_FILE" ]] || die "could not pull $1"
  say "ghcr.io refused $1: the images may be private."
  ask_ghcr_token
  ghcr_login
  docker pull -q "$1" >/dev/null || die "could not pull $1"
}

fetch() {  # fetch NAME DEST_DIR
  local code
  if [[ -n "$GH_TOKEN_FILE" ]]; then api_fetch "$1" "$2"; return; fi
  code=$(curl -sSL --proto '=https' --tlsv1.2 --retry 3 -w '%{http_code}' "$RELEASE_BASE_URL/$1" -o "$2/$1") || code=000
  [[ "$code" == 200 ]] && return 0
  rm -f "$2/$1"
  # Only a refusal points to a private repository; any other failure stops as before.
  [[ "$code" =~ ^(401|403|404)$ && "$RELEASE_BASE_URL" =~ $GITHUB_RELEASE_RE ]] ||
    die "could not download $RELEASE_BASE_URL/$1 (HTTP $code)"
  ask_github_token
  api_fetch "$1" "$2"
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
  step "3 of 8: Release check for $RELEASE_TAG (design 4.2 step 3, 4.5)"
  local work f dest="$RELEASE_DIR/$RELEASE_TAG"
  install -d -m 0700 /etc/bidsuite "$RELEASE_DIR"
  work=$(mktemp -d "$RELEASE_DIR/.download.XXXXXX")
  WORK_DIR="$work"   # removed on exit if any check stops the install
  # TODO(design): 4.5 ships the trusted root in the same release it verifies; pinning
  #   its hash outside the release is not decided.
  fetch sigstore-trusted-root.json "$work"
  for f in $RELEASE_FILES; do
    fetch "$f" "$work"
    fetch "$f.sigstore.json" "$work"
  done
  for f in $RELEASE_FILES; do verify_blob "$work" "$f"; done
  python3 -I "$work/release_manifest.py" check "$work/release-manifest.json" ||
    die "the release manifest failed the end-of-life check (design 4.3); nothing was installed"
  # Q4: never move to an older release (migrations cannot be undone).
  if [[ -n "$UPDATE_FROM" ]] && ! python3 -I - "$work/release-manifest.json" \
      "$RELEASE_DIR/$UPDATE_FROM/release-manifest.json" <<'PY'; then
import json, re, sys
new, old = (str(json.load(open(f, encoding="utf-8")).get("created", "")) for f in sys.argv[1:])
ok = all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) for d in (new, old)) and new >= old
sys.exit(0 if ok else f"release created {new or 'Unknown'} is older than the installed one's {old or 'Unknown'}")
PY
    die "$RELEASE_TAG is older than the installed $UPDATE_FROM; nothing was changed"
  fi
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
  step "4 of 8: Images by digest (design 4.2 step 4)"
  local dir="$RELEASE_DIR/$RELEASE_TAG" refs name ref
  refs=$(image_refs "$dir/release-manifest.json") || die "could not read image references"
  ghcr_login   # B90: private images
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
    pull "$ref"
    say "Pulled $name: $ref"
    case "$name" in   # compose.yaml takes each image by digest (B05a)
      bidsuite-app) IMAGE_ARGS+=(--image "BIDSUITE_IMAGE_APP=$ref") ;;
      caddy) IMAGE_ARGS+=(--image "BIDSUITE_IMAGE_PROXY=$ref") ;;
      postgres) IMAGE_ARGS+=(--image "BIDSUITE_IMAGE_DB=$ref") ;;
      clamav) IMAGE_ARGS+=(--image "BIDSUITE_IMAGE_SCAN=$ref") ;;
    esac
  done <<< "$refs"
  ghcr_logout
}

# ---- Step 5 ------------------------------------------------------------------------------
answers_py() { python3 -I "$RELEASE_DIR/$RELEASE_TAG/answers.py" "$@"; }

configure() {
  step "5 of 8: Configuration (design 4.2 step 5, 4B)"
  local dir="$RELEASE_DIR/$RELEASE_TAG"
  install -d -m 0700 "$CONFIG_DIR" "$SECRETS_DIR"
  if [[ -n "$UPDATE_FROM" ]]; then
    backup_before_update
  elif [[ -n "$ANSWERS_FILE" ]]; then
    say "Reading answers from $ANSWERS_FILE"
    answers_py check --answers "$ANSWERS_FILE" --out "$CONFIG_DIR/answers" ||
      die "the answers were refused; nothing was configured"
  else
    [[ -r /dev/tty && -w /dev/tty ]] || die "no terminal for the wizard; use --answers FILE"
    answers_py wizard --out "$CONFIG_DIR/answers" --private-dir "$SECRETS_DIR" ||
      die "the answers were refused; nothing was configured"
  fi
  answers_py env --answers "$CONFIG_DIR/answers" --compose-env "$CONFIG_DIR/bidsuite.env" \
    --app-env "$CONFIG_DIR/app.env" --tls-dir "$TLS_DIR" --secrets-dir "$SECRETS_DIR" \
    "${IMAGE_ARGS[@]}" || die "could not write the settings files"
  install -d -m 0755 "$DEPLOY_DIR"
  install -m 0644 "$dir/compose.yaml" "$dir/Caddyfile" "$DEPLOY_DIR/"
  say "Settings written: $CONFIG_DIR/bidsuite.env, $CONFIG_DIR/app.env (0600); deploy files in $DEPLOY_DIR"
}

# ---- Step 6 ------------------------------------------------------------------------------
make_secrets() {
  step "6 of 8: Secrets (design 4.2 step 6)"
  answers_py secrets --answers "$CONFIG_DIR/answers" --dir "$SECRETS_DIR" \
    --app-uid "$APP_UID" --db-uid "$DB_UID" || die "could not write the secrets"
  # 4.2 step 6 "stores each AI connector key encrypted (Section 10)": answers.py writes ai_key,
  #   the key that encrypts each connector key in the database (B87).
  # B06 plan Q4: the age identity that backups are encrypted to; kept on a rerun.
  if [[ ! -e "$SECRETS_DIR/backup_key" ]]; then
    age-keygen -o "$SECRETS_DIR/backup_key" 2>/dev/null || die "could not make the backup key"
    chmod 0400 "$SECRETS_DIR/backup_key"
  fi
  say "Backups are encrypted to $SECRETS_DIR/backup_key. Copy that file somewhere safe, apart from"
  say "the backups: a restore on another host needs it."
  say "AI connector keys are encrypted with $SECRETS_DIR/ai_key. Copy it somewhere safe too: a"
  say "restore on another host needs it, or each AI connector key must be entered again."
  say "Secrets are in $SECRETS_DIR (root-only folder). Delete any password or secret file you"
  say "gave in the answers once the install has finished."
}

# ---- Step 7 ------------------------------------------------------------------------------
compose() { docker compose --env-file "$CONFIG_DIR/bidsuite.env" -f "$DEPLOY_DIR/compose.yaml" "$@"; }
manage() { compose exec -T web python manage.py "$@"; }

setup_log() {   # B114: the full output is kept in the setup log (root only)
  install -d -m 0700 "$LOG_DIR"
  [[ -e "$SETUP_LOG" ]] || install -m 0600 /dev/null "$SETUP_LOG"
}

quietly() {   # B114: change-log JSON lines (one per seeded row) go to the setup log only
  setup_log
  "$@" | tee -a "$SETUP_LOG" | { grep -v '^{' || true; }
}

migrate_db() {   # B114: a count every 25 changes in place of one line per migration
  setup_log
  say "Setting up the database. On a small server this takes several minutes."
  compose run --rm --no-deps -T web python manage.py migrate --noinput | tee -a "$SETUP_LOG" |
    awk '/^  Applying / { n++; if (n % 25 == 0) { printf "  %d database changes applied\n", n; fflush() }; next }
         /^(Operations to perform|Running migrations|  Apply all migrations)/ { next }
         { print; fflush() }
         END { if (n) printf "  %d database changes applied in all\n", n }' ||
    die "database migrations failed (details: $SETUP_LOG)"
}

check_digests() {
  local key ref
  for key in $IMAGE_KEYS; do   # every image by digest, or nothing starts (B05a)
    ref=$(sed -n "s/^$key='\(.*\)'\$/\1/p" "$CONFIG_DIR/bidsuite.env")
    [[ "$ref" =~ @sha256:[0-9a-f]{64}$ ]] || die "$key is not set to an image by digest in $CONFIG_DIR/bidsuite.env; nothing was started"
  done
}

seed_library() {
  if [[ "$(answers_py get --answers "$CONFIG_DIR/answers" example_pack)" == yes ]]; then
    quietly manage seed_library --example-pack || die "seeding the Master Library failed"
  else
    quietly manage seed_library || die "seeding the Master Library failed"
  fi
  # B90: the form library register (7.10, 4C). Seeding again adds nothing. On an update a row
  #   the new release words differently is refused; the update goes on and says so.
  if ! quietly manage seed_forms; then
    [[ -n "$UPDATE_FROM" ]] || die "seeding the form library failed"
    say "WARNING: the form library was not reseeded; the rows already seeded are kept."
  fi
}

start_and_seed() {
  step "7 of 8: Start, migrations, seed and accounts (design 4.2 step 7)"
  local profile mode name file min created=()
  check_digests
  profile=$(answers_py get --answers "$CONFIG_DIR/answers" security_profile)
  mode=$(answers_py get --answers "$CONFIG_DIR/answers" signin_mode)
  install -d -m 0750 -o "$APP_UID" -g "$APP_UID" "$DATA_DIR/files" "$DATA_DIR/backups"
  # postgres:18 (user 999) must reach its data folder under the mount (found in B05b).
  install -d -m 0700 -o "$DB_UID" -g "$DB_UID" "$DATA_DIR/db"
  compose up -d --no-build --wait db || die "the database did not start"
  # Q14: migrations in a one-off web container before the stack starts.
  migrate_db
  compose up -d --no-build --wait --wait-timeout 900 || die "the stack did not become healthy (docker compose ps)"
  seed_library   # the A3 step definitions come with migration estimating 0005 (B90 checked)
  if [[ "$mode" != sso ]]; then   # Q9: no local first Administrator in sso mode
    file="$SECRETS_DIR/first_admin_password"
    name=$(answers_py get --answers "$CONFIG_DIR/answers" first_admin_username)
    # A rerun keeps an existing matching account; its password file was deleted after use.
    [[ -e "$file" ]] || file=/dev/null
    manage create_administrator --username "$name" \
      --name "$(answers_py get --answers "$CONFIG_DIR/answers" first_admin_name)" \
      --email "$(answers_py get --answers "$CONFIG_DIR/answers" first_admin_email)" \
      --password-stdin < "$file" || die "could not create the first Administrator $name"
    [[ "$file" == /dev/null ]] || rm -f "$file"   # used once (B05b plan Q4)
    created+=("$name (first Administrator)")
  fi
  if [[ "$profile" == Enclave ]]; then   # Q10: two break-glass accounts, or stop
    min=$(answers_py get --answers "$CONFIG_DIR/answers" password_min_length)
    for name in $BREAK_GLASS; do
      file="$SECRETS_DIR/$name"
      if ! manage create_administrator --check-break-glass "$name" >/dev/null 2>&1; then
        [[ -e "$file" ]] || answers_py password --out "$file" --length "$((min > 24 ? min : 24))" ||
          die "could not make the password for $name"
        manage create_administrator --username "$name" --name "Break-glass Administrator ${name##*-}" \
          --break-glass --password-stdin < "$file" || die "could not create the break-glass account $name"
      fi
      created+=("$name (break-glass)")
    done
    # shellcheck disable=SC2086  # the two names
    manage create_administrator --check-break-glass $BREAK_GLASS ||
      die "the Enclave profile needs both break-glass accounts (design 11.1); the install is not finished"
    say "Break-glass passwords are in $SECRETS_DIR/break-glass-1 and break-glass-2 (root only)."
    say "Record each one sealed as your SSP says, then delete both files. MFA is set at each first sign-in."
  fi
  company_setup "$mode" "$profile"
  write_install_log "${created[@]}"
  say "Install log: $INSTALL_LOG"
}

company_setup() {   # B115: work types and business units from the answers (1A, 4B)
  local mode="$1" profile="$2" admin types
  types=$(answers_py get --answers "$CONFIG_DIR/answers" work_types)
  if [[ "$mode" != sso ]]; then
    admin=$(answers_py get --answers "$CONFIG_DIR/answers" first_admin_username)
  elif [[ "$profile" == Enclave ]]; then
    admin=break-glass-1
  else   # sso on Standard: no local Administrator to record the change
    say "Work types and business units: set them on Administration after the first SSO sign-in."
    return 0
  fi
  quietly manage company_setup --as "$admin" --work-types "${types:-both}" \
    --units "$(answers_py get --answers "$CONFIG_DIR/answers" business_units)" ||
    die "could not set the work types and business units from the answers"
}

write_install_log() {   # Q15 and B05b plan Q5; no passwords or secrets
  local key added
  added=$(comm -13 "$DPKG_BEFORE" "$DPKG_AFTER" 2>/dev/null || true)
  install -d -m 0700 "$LOG_DIR"
  {
    say "BidSuite install log (design 4.2 step 7)"
    say "Finished (UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    say "Release: $RELEASE_TAG"
    say "Host: $(. /etc/os-release && printf '%s %s' "${NAME:-}" "${VERSION_ID:-}") on $(dpkg --print-architecture)"
    say "Images:"
    for key in $IMAGE_KEYS; do sed -n "s/^$key='\(.*\)'\$/  $key=\1/p" "$CONFIG_DIR/bidsuite.env"; done
    say "Accounts created or kept:"
    if (($#)); then printf '  %s\n' "$@"; else say "  none (sso sign-in: Administrators come from the SSO group)"; fi
    say "Containers:"
    compose ps --format '  {{.Service}} {{.State}} {{.Health}}'
    say "Packages added:"
    if [[ -n "$added" ]]; then printf '  %s\n' "${added//$'\n'/$'\n'  }"; else say "  none"; fi
  } > "$INSTALL_LOG.tmp"
  chmod 0600 "$INSTALL_LOG.tmp"
  mv "$INSTALL_LOG.tmp" "$INSTALL_LOG"
}

# ---- Update mode (B06b) ------------------------------------------------------------------
backup_before_update() {   # Q8: a backup before every update; then the settings are saved (Q5)
  local out
  say "Updating $UPDATE_FROM to $RELEASE_TAG: the installed answers are kept (no wizard)."
  out=$("$COMMAND" backup) || die "the backup before the update failed; nothing was changed"
  say "$out"
  out=$(sed -n 's/^Backup written: \(.*\) (.*$/\1/p' <<< "$out")
  [[ -f "$out" ]] || die "the backup before the update was not found; nothing was changed"
  compose stop web worker >/dev/null || die "could not stop web and worker; nothing was changed"
  UPDATE_BACKUP="$out"
  SAVED="$CONFIG_DIR/before-update-$(date -u +%Y%m%dT%H%M%SZ)"
  install -d -m 0700 "$SAVED"
  { cp -p "$CONFIG_DIR/bidsuite.env" "$CONFIG_DIR/app.env" "$SAVED/" && cp -a "$DEPLOY_DIR" "$SAVED/deploy"; } ||
    die "could not save the settings"
  say "Settings of $UPDATE_FROM saved in $SAVED"
}

update_start() {   # design 4.3: "bidsuite update takes a backup first, then migrates"
  step "7 of 8: Migrations and start (update from $UPDATE_FROM)"
  check_digests
  # B87: a release from before the AI key file gets one; an existing file is kept.
  answers_py ai-key --dir "$SECRETS_DIR" --app-uid "$APP_UID" || die "could not write the AI key file"
  compose up -d --no-build --wait db || die "the database did not start"
  migrate_db
  compose up -d --no-build --wait --wait-timeout 900 || die "the stack did not become healthy (docker compose ps)"
  seed_library
  # TODO(design): 4.3 "a lockfile that is out of date (uv lock --check)": the host has no uv or
  #   pyproject; the check runs in the release pipeline before signing (B06b plan Q9).
  # A release that adds a secret adds its own update step (step 6 is not rerun, Q6): B87's
  #   ai_key is written above, before the stack starts.
}

roll_back() {   # Q5: put back the saved settings, then restore the pre-update backup
  set +e
  cd /   # never inside a folder the rollback rewrites
  printf '\nThe update to %s failed. Putting back %s from %s\n' "$RELEASE_TAG" "$UPDATE_FROM" "$UPDATE_BACKUP" >&2
  if [[ -n "$SAVED" ]]; then
    cp -p "$SAVED/bidsuite.env" "$SAVED/app.env" "$CONFIG_DIR/"
    cp -p "$SAVED/deploy/"* "$DEPLOY_DIR/"   # in place: a shell may be sitting in that folder
  fi
  if "$COMMAND" restore "$UPDATE_BACKUP" --yes >&2; then
    printf 'Rolled back: %s runs again with the records and files of %s.\n' "$UPDATE_FROM" "$UPDATE_BACKUP" >&2
  else
    printf 'ROLLBACK FAILED. Restore by hand: sudo bidsuite restore %s (settings: %s)\n' \
      "$UPDATE_BACKUP" "${SAVED:-not saved}" >&2
  fi
}

write_update_log() {   # appended to the install log; no passwords or secrets
  local key
  {
    say ""
    say "Update (UTC $(date -u +%Y-%m-%dT%H:%M:%SZ)): $UPDATE_FROM -> $RELEASE_TAG"
    say "Backup taken first: $TAKEN_BACKUP"
    say "Settings before the update: $SAVED"
    say "Images:"
    for key in $IMAGE_KEYS; do sed -n "s/^$key='\(.*\)'\$/  $key=\1/p" "$CONFIG_DIR/bidsuite.env"; done
    say "Containers:"
    compose ps --format '  {{.Service}} {{.State}} {{.Health}}'
  } >> "$INSTALL_LOG"
  chmod 0600 "$INSTALL_LOG"
}

# ---- Step 8 ------------------------------------------------------------------------------
health_check() {   # Q11: every service healthy and the sign-in page answers over HTTPS
  local site="$1" svc health code=""
  for svc in $SERVICES; do
    health=$(compose ps --format '{{.Service}} {{.Health}}' | awk -v s="$svc" '$1 == s { print $2 }')
    [[ "$health" == healthy ]] || die "health check: $svc is ${health:-not running} (docker compose ps)"
  done
  for _ in $(seq 1 30); do
    # -k: this probe checks that the stack answers on this host, not certificate trust.
    code=$(curl -ks --resolve "$site:443:127.0.0.1" -o /dev/null -w '%{http_code}' \
           "https://$site/accounts/login/" || true)
    [[ "$code" == 200 ]] && break
    sleep 2
  done
  [[ "$code" == 200 ]] || die "health check: https://$site/accounts/login/ answered ${code:-nothing}"
  say "Health check passed: $SERVICES healthy; sign-in page answers."
}

finish() {
  step "8 of 8: Finish (design 4.2 step 8)"
  local site
  site=$(answers_py get --answers "$CONFIG_DIR/answers" site_address)
  health_check "$site"
  # Q12: root only. Written beside it and renamed: a running bidsuite update keeps reading the old one.
  install -m 0700 "$RELEASE_DIR/$RELEASE_TAG/bidsuite.sh" "$COMMAND.new" && mv -f "$COMMAND.new" "$COMMAND"
  printf '%s\n' "$RELEASE_TAG" > "$INSTALLED.new" && chmod 0600 "$INSTALLED.new" && mv -f "$INSTALLED.new" "$INSTALLED"
  # Q3: bidsuite update takes install.sh from here and accepts this repository's release workflow
  #   at any v* tag (the new tag is not known in advance).
  # shellcheck disable=SC2001  # one sed escapes every regex character
  printf 'LATEST_URL=%s\nSIGNER_RE=^%s@refs/tags/v.+$\n' "$RELEASE_LATEST_URL" \
    "$(sed 's/[].^$*+?(){}|[\\]/\\&/g' <<< "${SIGNER_IDENTITY%@refs/tags/*}")" > "$SOURCE"
  chmod 0600 "$SOURCE"
  keep_tokens
  if [[ -n "$UPDATE_FROM" ]]; then
    TAKEN_BACKUP="$UPDATE_BACKUP"
    UPDATE_BACKUP=""   # the new release runs: no rollback from here on
    write_update_log
  fi
  # Q10: starts the stack after Docker at boot; the containers also restart unless stopped.
  cat > "$UNIT" <<UNIT
[Unit]
Description=BidSuite Web (design 4.2 step 8)
Requires=docker.service
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
TimeoutStartSec=960
ExecStart=/usr/bin/docker compose --env-file $CONFIG_DIR/bidsuite.env -f $DEPLOY_DIR/compose.yaml up -d --no-build --wait --wait-timeout 900
ExecStop=/usr/bin/docker compose --env-file $CONFIG_DIR/bidsuite.env -f $DEPLOY_DIR/compose.yaml stop

[Install]
WantedBy=multi-user.target
UNIT
  chmod 0644 "$UNIT"
  # B89: scheduled backups. The timer only asks the app whether a backup is due; the schedule
  #   is set on Administration -> Install settings (Off stops them).
  cat > "$BACKUP_UNIT.service" <<SERVICE
[Unit]
Description=BidSuite scheduled backup check (design 4.4)
Requisite=bidsuite.service
After=bidsuite.service

[Service]
Type=oneshot
TimeoutStartSec=3h
Nice=10
IOSchedulingClass=idle
ExecStart=$COMMAND scheduled-backup
SERVICE
  cat > "$BACKUP_UNIT.timer" <<TIMER
[Unit]
Description=Check every 15 minutes whether a BidSuite backup is due (design 4.4)

[Timer]
OnCalendar=*:0/15
Persistent=true

[Install]
WantedBy=timers.target
TIMER
  chmod 0644 "$BACKUP_UNIT.service" "$BACKUP_UNIT.timer"
  systemctl daemon-reload
  systemctl enable bidsuite.service || die "could not enable bidsuite.service"
  systemctl enable --now bidsuite-backup.timer || die "could not enable bidsuite-backup.timer"
  say "Installed $COMMAND (status, versions, backup, scheduled-backup, restore, update), $UNIT"
  say "and bidsuite-backup.timer (scheduled backups; the schedule is set in the app)."
  say ""
  [[ -z "$UPDATE_FROM" ]] || say "Updated $UPDATE_FROM to $RELEASE_TAG. The backup taken first: $TAKEN_BACKUP"
  say "BidSuite is ready. Sign in at: https://$site/"
}

main() {
  parse_args "$@"
  check_stamped
  local s steps="$STEPS"
  if [[ -r "$INSTALLED" ]]; then   # B06b plan Q1: an installed host is updated
    UPDATE_FROM=$(cat "$INSTALLED")
    [[ -z "$ANSWERS_FILE$STOP_GIVEN" ]] || die "BidSuite $UPDATE_FROM is installed here: this is an update, which takes neither --answers nor --stop-after"
    [[ "$UPDATE_FROM" != "$RELEASE_TAG" ]] || die "this host already runs $RELEASE_TAG; nothing to update (B06b plan Q4)"
    [[ -x "$COMMAND" ]] || die "$COMMAND is missing; the update needs it for the backup first"
    if [[ "${BIDSUITE_LOCKED:-}" != 1 ]]; then   # B89: no scheduled backup during an update
      exec 9> /run/bidsuite.lock
      flock -n 9 || die "a bidsuite backup, restore or update is running; try again when it has finished"
      export BIDSUITE_LOCKED=1
    fi
    steps="$UPDATE_STEPS"
    kept_tokens
  fi
  for s in $steps; do
    case "$s" in
      preflight) preflight ;;
      packages) host_packages ;;
      release) release_check ;;
      images) images ;;
      config) configure ;;
      secrets) make_secrets ;;
      start) if [[ -n "$UPDATE_FROM" ]]; then update_start; else start_and_seed; fi ;;
      finish) finish ;;
    esac
    if [[ "$s" == "$STOP_AFTER" && "$s" != finish ]]; then
      say ""
      say "Stopped after step: $s."
      exit 0
    fi
  done
}

# Tests source this file with BIDSUITE_INSTALL_SOURCED=1 to run single steps.
[[ "${BIDSUITE_INSTALL_SOURCED:-}" == 1 ]] || main "$@"
