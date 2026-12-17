#!/usr/bin/env bash
# The bidsuite command (design 4.2 step 8, 4.4). Installed by install.sh step 8 as
# /usr/local/sbin/bidsuite (root only, B06 plan Q12) from the signed release file bidsuite.sh.
#   bidsuite status                   containers and health, release, newest backup, free space
#   bidsuite versions                 release, images by digest, components and supported-until
#   bidsuite backup                   encrypted backup into /srv/bidsuite/backups (4.4)
#   bidsuite scheduled-backup         a backup if the schedule set in the app says one is due (B89)
#   bidsuite restore FILE [--key KEYFILE] [--yes]
#   bidsuite update [--yes]           newest signed release: backup, migrate, start (B06b plan Q1-Q9)
#   bidsuite rotate-ai-key            not in this release (B06 plan Q1: the AI connectors block)
#
# A backup is one age-encrypted tar (B06 plan Q3/Q4) holding db.dump (pg_dump -Fc), files.tar
# (/srv/bidsuite/files) and backup.json (release, images, profile, sign-in mode, sha256 of
# each part). Settings and secrets in /etc/bidsuite are never in a backup (Q5; 11.1).
# Web and worker are stopped while a backup or restore runs (Q6).
# B89: bidsuite-backup.timer runs `bidsuite scheduled-backup` every 15 minutes. It asks the app
#   (manage.py backup_due) whether the schedule set on Administration -> Install settings makes
#   a backup due, runs one, copies it to the second location when that is a folder on this
#   host, and reports the result back. TODO(design): 4.4 says the worker runs scheduled backups;
#   the worker cannot stop itself or read the backup key, so the host runs them (plan Q4).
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

record() {   # record RESULT: keep a scheduled run's result in the app (Administration -> Backups)
  compose exec -T web python manage.py backup_due --record "$1" >/dev/null ||
    say "could not record the result in BidSuite" >&2
}

second_copy() {   # second_copy FILE LOCATION: prints what happened; returns 1 if not copied
  local file="$1" loc="$2" real tmp
  [[ "$loc" =~ ^/[A-Za-z0-9._/\ -]+$ ]] || { say "NOT copied: the second location is not a folder path on this host"; return 1; }
  real=$(realpath -e -- "$loc" 2>/dev/null) && [[ -d "$real" ]] ||
    { say "NOT copied: $loc is not a folder on this host"; return 1; }
  case "$real/" in
    "$DATA_DIR"/*|/|/etc/*|/usr/*|/bin/*|/sbin/*|/lib*|/boot/*|/proc/*|/sys/*|/dev/*|/run/*|/tmp/*|/var/tmp/*)
      say "NOT copied: $real is not allowed as a second location"; return 1 ;;
  esac
  # Root writes there, so only root may be able to change the folder (no planted links).
  [[ "$(stat -c '%u' "$real")" == 0 && ! -k "$real" && $(( 0$(stat -c '%a' "$real") & 022 )) == 0 ]] ||
    { say "NOT copied: $real must be owned by root and not writable by group or others"; return 1; }
  # A missing drive leaves an empty mount folder on the system disk: require a mount or a marker.
  mountpoint -q "$real" || [[ -f "$real/.bidsuite-backups" ]] ||
    { say "NOT copied: $real is not mounted (or put an empty .bidsuite-backups file in it)"; return 1; }
  (( $(df -Pk "$real" | awk 'NR == 2 { print $4 }') > $(du -k "$file" | cut -f1) )) ||
    { say "NOT copied: not enough free space in $real"; return 1; }
  tmp=$(mktemp "$real/.bidsuite.XXXXXX") || { say "NOT copied: cannot write in $real"; return 1; }
  if cat -- "$file" > "$tmp" && mv -f -- "$tmp" "$real/${file##*/}"; then
    say "copied to $real"
  else
    rm -f -- "$tmp"
    say "NOT copied to $real (copy failed)"; return 1
  fi
}

cmd_scheduled_backup() {
  need_root scheduled-backup
  local newest stamp answer why location out rc file result copy size free
  newest=$(find "$BACKUP_DIR" -maxdepth 1 -name 'bidsuite-*.tar.age' -printf '%T@ %s\n' 2>/dev/null |
           sort -rn | awk 'NR == 1')
  stamp=${newest%% *}
  answer=$(compose exec -T web python manage.py backup_due --newest "${stamp:-none}") ||
    die "could not ask BidSuite whether a backup is due (bidsuite status)"
  why=$(sed -n 2p <<< "$answer")
  location=$(sed -n '3s/^location=//p' <<< "$answer")
  if [[ "$(sed -n 1p <<< "$answer")" != "due" ]]; then say "No backup due: $why"; return 0; fi
  say "Backup due: $why"
  # Refuse before stopping the app when the newest backup's size twice over is not free.
  size=${newest##* }
  [[ "$size" =~ ^[0-9]+$ ]] || size=0
  free=$(( $(df -Pk "$BACKUP_DIR" | awk 'NR == 2 { print $4 }') * 1024 ))
  if (( free < 2 * size )); then
    result="failed: not enough free space in $BACKUP_DIR for another backup"
    say "$result"; record "$result"; exit 1
  fi
  rc=0
  out=$("$0" backup 2>&1) || rc=$?
  say "$out"
  if ((rc)); then
    result="failed: $(grep -m1 '^STOPPED:' <<< "$out" | cut -c10- || true)"
  else
    file=$(sed -n 's/^Backup written: \(.*\) (.*$/\1/p' <<< "$out")
    result="ok: ${file##*/}"
    if [[ -n "$location" ]]; then
      copy=$(second_copy "$file" "$location") || rc=1
      result="$result; $copy"
    fi
  fi
  say "$result"
  record "$result"
  ((rc == 0)) || exit 1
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
# B90: a private repository is read with the token the install kept in $SECRETS_DIR/github_token.
latest_asset() {  # latest_asset URL NAME: a private repository's newest release file (B90)
  local id api tok
  [[ "$1" =~ ^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/releases/latest/download$ ]] ||
    die "the kept GitHub token works only for a github.com release"
  api="https://api.github.com/repos/${BASH_REMATCH[1]}/${BASH_REMATCH[2]}/releases"
  tok=$(head -c 400 "$SECRETS_DIR/github_token" | tr -d '\r\n')
  [[ "$tok" =~ ^[A-Za-z0-9_]{20,255}$ ]] ||
    die "$SECRETS_DIR/github_token does not hold a GitHub token: put a new one there (one line, root 0400) or run the new install.sh with --github-token-file"
  printf 'Authorization: Bearer %s\nX-GitHub-Api-Version: 2022-11-28\n' "$tok" > "$WORK/headers"
  [[ -s "$WORK/release.json" ]] ||
    curl -fsSL --proto '=https' --tlsv1.2 --retry 3 -H @"$WORK/headers" -H 'Accept: application/vnd.github+json' \
      "$api/latest" -o "$WORK/release.json" ||
      die "GitHub refused the kept token ($SECRETS_DIR/github_token; a fine-grained token may have expired: put a new one there, one line, root 0400); nothing was changed"
  id=$(python3 -I -c 'import json, sys
for a in json.load(open(sys.argv[1], encoding="utf-8")).get("assets", []):
    if a.get("name") == sys.argv[2] and isinstance(a.get("id"), int): print(a["id"])' "$WORK/release.json" "$2")
  [[ "$id" =~ ^[0-9]+$ ]] || die "the newest release has no $2; nothing was changed"
  curl -fsSL --proto '=https' --tlsv1.2 --retry 3 -H @"$WORK/headers" -H 'Accept: application/octet-stream' \
    "$api/assets/$id" -o "$WORK/$2" ||
    die "could not download $2; nothing was changed"
}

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
    if [[ -r "$SECRETS_DIR/github_token" ]]; then latest_asset "$url" "$f"; continue; fi   # B90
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

lock() {   # one backup, scheduled backup, restore or update at a time (B89)
  [[ "${BIDSUITE_LOCKED:-}" == 1 ]] && return 0   # a child of the run that holds it
  exec 9> /run/bidsuite.lock
  if ! flock -n 9; then
    if [[ "$1" == scheduled-backup ]]; then
      say "Skipped: another backup, restore or update is running."
      record "skipped: another backup, restore or update was running"; exit 0
    fi
    die "another bidsuite backup, restore or update is running; try again when it has finished"
  fi
  export BIDSUITE_LOCKED=1
}

main() {
  local cmd="${1:-}"
  (($#)) && shift
  case "$cmd" in backup|scheduled-backup|restore|update) need_root "$cmd"; lock "$cmd" ;; esac
  case "$cmd" in
    status) cmd_status ;;
    versions) cmd_versions ;;
    backup) cmd_backup ;;
    scheduled-backup) cmd_scheduled_backup ;;
    restore) cmd_restore "$@" ;;
    update) cmd_update "$@" ;;
    rotate-ai-key)
      say "bidsuite $cmd is not available in this release (design 4.2 step 8; B06 plan Q1)." >&2
      exit 2 ;;
    *) sed -n '2,11p' "$0" >&2; exit 2 ;;
  esac
}

[[ "${BIDSUITE_CMD_SOURCED:-}" == 1 ]] || main "$@"
