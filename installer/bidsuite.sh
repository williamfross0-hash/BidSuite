#!/usr/bin/env bash
# The bidsuite command (design 4.2 step 8, 4.4). Installed by install.sh step 8 as
# /usr/local/sbin/bidsuite (root only, B06 plan Q12) from the signed release file bidsuite.sh.
#   bidsuite status                   containers and health, release, newest backup, free space
#   bidsuite versions                 release, images by digest, components and supported-until
#   bidsuite backup                   encrypted backup into /srv/bidsuite/backups (4.4)
#   bidsuite restore FILE [--key KEYFILE] [--yes]
#   bidsuite update [--yes]           newest signed release: backup, migrate, start (B06b plan Q1-Q9)
#   bidsuite rotate-ai-key            not in this release (B06 plan Q1: the AI connectors block)
#
# A backup is one age-encrypted tar (B06 plan Q3/Q4) holding db.dump (pg_dump -Fc), files.tar
# (/srv/bidsuite/files) and backup.json (release, images, profile, sign-in mode, sha256 of
# each part). Settings and secrets in /etc/bidsuite are never in a backup (Q5; 11.1).
# Web and worker are stopped while a backup or restore runs (Q6).
# TODO(design): 4.4 "worker ... scheduled backups" and "optionally to a second location set at
#   install": no 4B schedule or second-location answer exists yet; backups run on demand only.
set -euo pipefail
umask 077

readonly CONFIG_DIR="/etc/bidsuite"
readonly SECRETS_DIR="$CONFIG_DIR/secrets"
readonly DEPLOY_DIR="$CONFIG_DIR/deploy"
readonly RELEASE_DIR="$CONFIG_DIR/release"
readonly INSTALLED="$CONFIG_DIR/installed-release"   # written by install.sh step 8
readonly BACKUP_KEY="$SECRETS_DIR/backup_key"         # age identity, root 0400 (Q4)
readonly DATA_DIR="/srv/bidsuite"
readonly BACKUP_DIR="$DATA_DIR/backups"
readonly DB_NAME="bidsuite" DB_USER="bidsuite"        # compose.yaml POSTGRES_DB / POSTGRES_USER
readonly PARTS="backup.json db.dump files.tar"
readonly IMAGE_KEYS="BIDSUITE_IMAGE_APP BIDSUITE_IMAGE_PROXY BIDSUITE_IMAGE_DB BIDSUITE_IMAGE_SCAN"
readonly SOURCE="$CONFIG_DIR/release-source"          # written by install.sh step 8 (B06b)
readonly SIGNER_ISSUER="https://token.actions.githubusercontent.com"   # design 4.5

WORK=""
APP_STOPPED=""
cleanup() {
  if [[ -n "$APP_STOPPED" ]]; then compose up -d --no-build --wait >/dev/null 2>&1 || true; fi
  [[ -z "$WORK" ]] || rm -rf "$WORK"
}
trap cleanup EXIT

say() { printf '%s\n' "$*"; }
die() { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }
compose() { docker compose --env-file "$CONFIG_DIR/bidsuite.env" -f "$DEPLOY_DIR/compose.yaml" "$@"; }
dbexec() { compose exec -T -u postgres db "$@"; }
release() { [[ -r "$INSTALLED" ]] || die "$INSTALLED is missing; install.sh step 8 has not run"; cat "$INSTALLED"; }
answer() { python3 -I "$RELEASE_DIR/$(release)/answers.py" get --answers "$CONFIG_DIR/answers" "$1"; }
image() { sed -n "s/^$1='\(.*\)'\$/\1/p" "$CONFIG_DIR/bidsuite.env"; }
need_root() { [[ "$(id -u)" == 0 ]] || die "run as root (sudo bidsuite $1)"; }
confirm() {   # confirm WORD: a person types WORD on the terminal
  local reply
  [[ -r /dev/tty ]] || die "no terminal to confirm; add --yes"
  printf 'Type %s to go on: ' "$1" > /dev/tty
  read -r reply < /dev/tty
  [[ "$reply" == "$1" ]] || die "not confirmed; nothing was changed"
}

stop_app() { compose stop web worker >/dev/null || die "could not stop web and worker"; APP_STOPPED=1; }
start_app() {
  compose up -d --no-build --wait --wait-timeout 900 >/dev/null || die "the stack did not become healthy (bidsuite status)"
  APP_STOPPED=""
}

cmd_status() {
  local newest
  say "Release: $(release)"
  say "Containers:"
  compose ps --all --format '{{.Service}} {{.State}} {{.Health}}' | sed 's/^/  /'
  newest=$(find "$BACKUP_DIR" -maxdepth 1 -name 'bidsuite-*.tar.age' -printf '%T@ %f\n' 2>/dev/null |
           sort -rn | awk 'NR == 1 { print $2 }')
  say "Newest backup: ${newest:-none}"
  say "Free on $DATA_DIR: $(df -Pk "$DATA_DIR" | awk 'NR == 2 { printf "%.1f GiB", $4 / 1048576 }')"
}

cmd_versions() {
  local tag key
  tag=$(release)
  say "Release: $tag"
  say "Images:"
  for key in $IMAGE_KEYS; do say "  $key=$(image "$key")"; done
  say "Components (name, version, supported until, source):"
  python3 -I - "$RELEASE_DIR/$tag/release-manifest.json" <<'PY'
import json, sys
for c in json.load(open(sys.argv[1], encoding="utf-8"))["components"]:
    print(" ", c.get("name"), c.get("version"), c.get("supported_until"), c.get("supported_until_source"))
PY
}

cmd_backup() {
  need_root backup
  local stamp out recipient p
  [[ -r "$BACKUP_KEY" ]] || die "the backup key $BACKUP_KEY is missing"
  recipient=$(age-keygen -y "$BACKUP_KEY") || die "could not read the backup key"
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  out="$BACKUP_DIR/bidsuite-$stamp.tar.age"
  WORK=$(mktemp -d "$BACKUP_DIR/.backup.XXXXXX")
  stop_app
  dbexec pg_dump -U "$DB_USER" -d "$DB_NAME" -Fc > "$WORK/db.dump" || die "pg_dump failed"
  tar -C "$DATA_DIR" --numeric-owner -cf "$WORK/files.tar" files || die "could not read $DATA_DIR/files"
  start_app
  {
    printf '{"format": 1, "created": "%s", "release": "%s",\n' "$stamp" "$(release)"
    printf ' "security_profile": "%s", "signin_mode": "%s",\n' "$(answer security_profile)" "$(answer signin_mode)"
    printf ' "images": {'
    for p in $IMAGE_KEYS; do printf '"%s": "%s"%s' "$p" "$(image "$p")" "$([[ $p == *SCAN ]] || echo ', ')"; done
    printf '},\n "sha256": {"db.dump": "%s", "files.tar": "%s"}}\n' \
      "$(sha256sum < "$WORK/db.dump" | cut -d' ' -f1)" "$(sha256sum < "$WORK/files.tar" | cut -d' ' -f1)"
  } > "$WORK/backup.json"
  # shellcheck disable=SC2086  # the three part names
  tar -C "$WORK" -cf - $PARTS | age -r "$recipient" -o "$out.part" || die "encryption failed"
  chmod 0600 "$out.part"
  mv "$out.part" "$out"
  say "Backup written: $out ($(du -h "$out" | cut -f1))"
  say "It is encrypted to $BACKUP_KEY. Keep a copy of that key file somewhere safe and apart"
  say "from the backups: a restore on another host needs it (bidsuite restore FILE --key KEYFILE)."
  say "Copy $SECRETS_DIR/ai_key too: on another host, AI connector keys need it (or are re-entered)."
}

backup_value() { python3 -I -c 'import json, sys; v = json.load(open(sys.argv[1]))
for k in sys.argv[2].split(".", 1): v = v[k]
print(v)' "$WORK/backup.json" "$1"; }

cmd_restore() {
  need_root restore
  local file="" key="$BACKUP_KEY" yes="" stamp names p want
  while (($#)); do
    case "$1" in
      --key) [[ $# -ge 2 ]] || die "--key needs a file"; key="$2"; shift 2 ;;
      --yes) yes=1; shift ;;
      -*) die "unknown option: $1" ;;
      *) [[ -z "$file" ]] || die "give one backup file"; file="$1"; shift ;;
    esac
  done
  [[ -n "$file" && -r "$file" ]] || die "usage: bidsuite restore FILE [--key KEYFILE] [--yes]"
  [[ -r "$key" ]] || die "cannot read the key file $key"
  WORK=$(mktemp -d "$BACKUP_DIR/.restore.XXXXXX")
  age -d -i "$key" -o "$WORK/backup.tar" "$file" 2>/dev/null ||
    die "could not decrypt $file (wrong key or damaged file); nothing was changed"
  names=$(tar -tf "$WORK/backup.tar" | sort | tr '\n' ' ')
  [[ "$names" == "backup.json db.dump files.tar " ]] || die "$file does not hold a BidSuite backup; nothing was changed"
  tar -C "$WORK" -xf "$WORK/backup.tar" && rm -f "$WORK/backup.tar"
  for p in db.dump files.tar; do
    [[ "$(sha256sum < "$WORK/$p" | cut -d' ' -f1)" == "$(backup_value "sha256.$p")" ]] ||
      die "$p in $file does not match its checksum; nothing was changed"
  done
  # Q7: same release, security profile and sign-in mode, or refuse.
  for p in release security_profile signin_mode; do
    case "$p" in release) want=$(release) ;; *) want=$(answer "$p") ;; esac
    [[ "$(backup_value "$p")" == "$want" ]] ||
      die "the backup's $p is $(backup_value "$p") but this host's is $want; nothing was changed"
  done
  say "Restoring $file (made $(backup_value created), release $(backup_value release))."
  say "This replaces every record, account and file on this host with the backup's."
  [[ -n "$yes" ]] || confirm RESTORE
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  stop_app
  dbexec psql -q -v ON_ERROR_STOP=1 -U "$DB_USER" -d postgres \
    -c "DROP DATABASE IF EXISTS $DB_NAME WITH (FORCE)" -c "CREATE DATABASE $DB_NAME OWNER $DB_USER" ||
    die "could not recreate the database"
  dbexec pg_restore -U "$DB_USER" -d "$DB_NAME" --exit-on-error --single-transaction < "$WORK/db.dump" ||
    die "pg_restore failed; the database is empty: restore again from a good backup"
  # Q8: the files the restore replaces are kept for a person to remove.
  mv "$DATA_DIR/files" "$DATA_DIR/files.before-restore-$stamp"
  tar -C "$DATA_DIR" --numeric-owner -xpf "$WORK/files.tar" || die "could not unpack the files"
  start_app
  say "Restore finished. The files that were here are in $DATA_DIR/files.before-restore-$stamp."
  say "Accounts are now the backup's: this host's own first Administrator and break-glass"
  say "accounts were replaced. On Enclave, the break-glass files in $SECRETS_DIR no longer match."
  # TODO(design): 4.4 is silent on whether a restore writes an audit event, and on what
  #   happens to the second host's break-glass accounts (B06 plan Q9).
}

# B06b plan Q1/Q3: fetch the newest release's install.sh, check its signature offline against
# the installed trusted root, and run it; it updates this host (see install.sh, update mode).
# TODO(design): 4.5 "private GitHub repository": downloads need a token; how is not decided.
cmd_update() {
  need_root update
  local yes="" url re tag f
  while (($#)); do
    case "$1" in
      --yes) yes=1; shift ;;
      *) die "usage: bidsuite update [--yes]" ;;
    esac
  done
  tag=$(release)
  [[ -r "$SOURCE" ]] || die "$SOURCE is missing; run the new release's install.sh instead"
  url=$(sed -n 's/^LATEST_URL=//p' "$SOURCE")
  re=$(sed -n 's/^SIGNER_RE=//p' "$SOURCE")
  [[ "$url" =~ ^https://[A-Za-z0-9._:/-]+$ && "$re" == ^https://* ]] || die "$SOURCE is not valid"
  say "Updating release $tag to the newest release at $url."
  say "A backup is taken first; web and worker stop until the update has finished, and a"
  say "failed update restores that backup with release $tag."
  [[ -n "$yes" ]] || confirm UPDATE
  cd /   # the update rewrites /etc/bidsuite/deploy; a shell may be sitting in it
  WORK=$(mktemp -d)
  for f in install.sh install.sh.sigstore.json; do
    curl -fsSL --proto '=https' --tlsv1.2 --retry 3 "$url/$f" -o "$WORK/$f" ||
      die "could not download $url/$f; nothing was changed"
  done
  cosign verify-blob --offline --new-bundle-format \
    --trusted-root "$RELEASE_DIR/$tag/sigstore-trusted-root.json" \
    --bundle "$WORK/install.sh.sigstore.json" \
    --certificate-identity-regexp "$re" --certificate-oidc-issuer "$SIGNER_ISSUER" \
    "$WORK/install.sh" || die "signature check failed for the new install.sh; nothing was changed"
  bash "$WORK/install.sh"
}

main() {
  local cmd="${1:-}"
  (($#)) && shift
  case "$cmd" in
    status) cmd_status ;;
    versions) cmd_versions ;;
    backup) cmd_backup ;;
    restore) cmd_restore "$@" ;;
    update) cmd_update "$@" ;;
    rotate-ai-key)
      say "bidsuite $cmd is not available in this release (design 4.2 step 8; B06 plan Q1)." >&2
      exit 2 ;;
    *) sed -n '2,10p' "$0" >&2; exit 2 ;;
  esac
}

[[ "${BIDSUITE_CMD_SOURCED:-}" == 1 ]] || main "$@"
