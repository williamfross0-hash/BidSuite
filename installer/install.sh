#!/usr/bin/env bash
# BidSuite Web installer (design 4.2, 4.5). Part 1 (B04): preflight, host packages with
# Docker Engine from Docker's apt repository, release check, image pull. Part 2a (B05a):
# configuration wizard (or --answers FILE) and secrets. Part 2b (B05b): start, migrations,
# seed, first Administrator, break-glass accounts, install log. Part 3 (B06a): step 8, finish.
#
# Run the copy attached to a GitHub Release, which the release pipeline stamps with its
# repository, tag and app image (installer/stamp.sh). An unstamped copy refuses to run.
#   curl -fsSL https://github.com/<org>/bidsuite/releases/latest/download/install.sh | sudo bash
# Options: --stop-after preflight|packages|release|images|config|secrets|start|finish
#          (default: finish)
#          --answers FILE   unattended install: flat 'key: value' answers (installer/answers.py)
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
# Ubuntu's own package, 2.6.2 on 26.04 when checked 2026-11-26; age encrypts backups, B06 plan
# Q3: 1.2.1 on 26.04 and 1.1.1 on 24.04 when checked 2026-11-28).
readonly BASE_PACKAGES="ca-certificates curl tzdata python3-minimal gpg cosign unattended-upgrades age"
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
readonly DPKG_BEFORE="$LOG_DIR/dpkg-before.list"       # written once, before step 2 changes anything
readonly DPKG_AFTER="$LOG_DIR/dpkg-after.list"         # written at the end of step 2
readonly DATA_DIR="/srv/bidsuite"                      # files, backups, db (compose.yaml)
readonly BREAK_GLASS="break-glass-1 break-glass-2"     # fixed names (B05b plan Q1)
readonly IMAGE_KEYS="BIDSUITE_IMAGE_APP BIDSUITE_IMAGE_PROXY BIDSUITE_IMAGE_DB BIDSUITE_IMAGE_SCAN"
# Step 8 (B06a, design owner 2026-11-28, B06 plan Q10-Q12).
readonly COMMAND="/usr/local/sbin/bidsuite"
readonly UNIT="/etc/systemd/system/bidsuite.service"
readonly SERVICES="proxy web worker db scan"

STOP_AFTER="finish"
ANSWERS_FILE=""
IMAGE_ARGS=()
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
      --answers)
        [[ $# -ge 2 && -f "$2" && -r "$2" ]] || die "--answers needs a readable answers file"
        ANSWERS_FILE=$(realpath "$2"); shift 2 ;;
      -h|--help) sed -n '2,15p' "$0" 2>/dev/null || true; exit 0 ;;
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

dpkg_list() { dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' | awk '$1 == "ii" { print $2 }' | sort -u; }

host_packages() {
  step "2 of 8: Host packages and Docker Engine (design 4.2 step 2)"
  local p remove=() codename arch tmp fpr
  apt_get update
  # Ubuntu 24.04's archive has no cosign package (checked 2026-11-26); stop before
  # changing anything rather than fetch an unpinned binary.
  if [[ " $MISSING_PACKAGES " == *" cosign "* ]] && ! apt-cache show cosign >/dev/null 2>&1; then
    # TODO(design): 4.2 accepts 24.04 and 4.5 requires cosign verify, but where the
    #   installer gets cosign when the Ubuntu archive has none is not stated.
    die "cosign is not in this Ubuntu release's archive; the source of cosign here is not decided (design 4.5). Nothing was changed."
  fi
  install -d -m 0700 "$LOG_DIR"
  # Q15: the package state before the installer changed anything (kept across reruns).
  [[ -e "$DPKG_BEFORE" ]] || dpkg_list > "$DPKG_BEFORE"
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
  dpkg_list > "$DPKG_AFTER"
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
    case "$name" in   # compose.yaml takes each image by digest (B05a)
      bidsuite-app) IMAGE_ARGS+=(--image "BIDSUITE_IMAGE_APP=$ref") ;;
      caddy) IMAGE_ARGS+=(--image "BIDSUITE_IMAGE_PROXY=$ref") ;;
      postgres) IMAGE_ARGS+=(--image "BIDSUITE_IMAGE_DB=$ref") ;;
      clamav) IMAGE_ARGS+=(--image "BIDSUITE_IMAGE_SCAN=$ref") ;;
    esac
  done <<< "$refs"
}

# ---- Step 5 ------------------------------------------------------------------------------
answers_py() { python3 -I "$RELEASE_DIR/$RELEASE_TAG/answers.py" "$@"; }

configure() {
  step "5 of 8: Configuration (design 4.2 step 5, 4B)"
  local dir="$RELEASE_DIR/$RELEASE_TAG"
  install -d -m 0700 "$CONFIG_DIR" "$SECRETS_DIR"
  if [[ -n "$ANSWERS_FILE" ]]; then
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
  # TODO(design): 4.2 step 6 "stores each AI connector key encrypted (Section 10)": no AI
  #   connector table exists yet; the AI connectors block adds it.
  # B06 plan Q4: the age identity that backups are encrypted to; kept on a rerun.
  if [[ ! -e "$SECRETS_DIR/backup_key" ]]; then
    age-keygen -o "$SECRETS_DIR/backup_key" 2>/dev/null || die "could not make the backup key"
    chmod 0400 "$SECRETS_DIR/backup_key"
  fi
  say "Backups are encrypted to $SECRETS_DIR/backup_key. Copy that file somewhere safe, apart from"
  say "the backups: a restore on another host needs it."
  say "Secrets are in $SECRETS_DIR (root-only folder). Delete any password or secret file you"
  say "gave in the answers once the install has finished."
}

# ---- Step 7 ------------------------------------------------------------------------------
compose() { docker compose --env-file "$CONFIG_DIR/bidsuite.env" -f "$DEPLOY_DIR/compose.yaml" "$@"; }
manage() { compose exec -T web python manage.py "$@"; }

start_and_seed() {
  step "7 of 8: Start, migrations, seed and accounts (design 4.2 step 7)"
  local key ref profile mode name file min created=()
  for key in $IMAGE_KEYS; do   # every image by digest, or nothing starts (B05a)
    ref=$(sed -n "s/^$key='\(.*\)'\$/\1/p" "$CONFIG_DIR/bidsuite.env")
    [[ "$ref" =~ @sha256:[0-9a-f]{64}$ ]] || die "$key is not set to an image by digest in $CONFIG_DIR/bidsuite.env; nothing was started"
  done
  profile=$(answers_py get --answers "$CONFIG_DIR/answers" security_profile)
  mode=$(answers_py get --answers "$CONFIG_DIR/answers" signin_mode)
  install -d -m 0750 -o "$APP_UID" -g "$APP_UID" "$DATA_DIR/files" "$DATA_DIR/backups"
  # postgres:18 (user 999) must reach its data folder under the mount (found in B05b).
  install -d -m 0700 -o "$DB_UID" -g "$DB_UID" "$DATA_DIR/db"
  compose up -d --no-build --wait db || die "the database did not start"
  # Q14: migrations in a one-off web container before the stack starts.
  compose run --rm --no-deps -T web python manage.py migrate --noinput || die "database migrations failed"
  compose up -d --no-build --wait --wait-timeout 900 || die "the stack did not become healthy (docker compose ps)"
  if [[ "$(answers_py get --answers "$CONFIG_DIR/answers" example_pack)" == yes ]]; then
    manage seed_library --example-pack || die "seeding the Master Library failed"
  else
    manage seed_library || die "seeding the Master Library failed"
  fi
  # TODO(design): 4.2 step 7 also "loads the A3 step definitions" and seeds the form library
  #   (4C); neither exists yet. The blocks that own them add the steps.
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
  write_install_log "${created[@]}"
  say "Install log: $INSTALL_LOG"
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
  install -m 0700 "$RELEASE_DIR/$RELEASE_TAG/bidsuite.sh" "$COMMAND"   # Q12: root only
  printf '%s\n' "$RELEASE_TAG" > "$CONFIG_DIR/installed-release"
  chmod 0600 "$CONFIG_DIR/installed-release"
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
  systemctl daemon-reload
  systemctl enable bidsuite.service || die "could not enable bidsuite.service"
  say "Installed $COMMAND (status, versions, backup, restore) and $UNIT."
  say ""
  say "BidSuite is ready. Sign in at: https://$site/"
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
      config) configure ;;
      secrets) make_secrets ;;
      start) start_and_seed ;;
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
