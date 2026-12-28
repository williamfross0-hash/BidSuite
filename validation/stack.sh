#!/usr/bin/env bash
# Starts an isolated BidSuite (real PostgreSQL, Gunicorn with TLS, worker, ClamAV) on this machine only.
#   stack.sh up | down | reset | restart-web | stop-db | start-db | env
# Everything lives under $BSV_HOME (default /tmp/bsv). Nothing is sent outside this machine: no mail server,
# no AI connector and no external address is set.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/.." && pwd)
export BSV_HOME=${BSV_HOME:-/tmp/bsv} BSV_PORT=${BSV_PORT:-8443} BSV_DBPORT=${BSV_DBPORT:-5544} BSV_SCANPORT=${BSV_SCANPORT:-3399}
PY=${BSV_PY:-$REPO/.venv/bin/python}
PGBIN=${BSV_PGBIN:-$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)}
mkdir -p "$BSV_HOME"/{files,secrets,log,scan,clamdb,backups}
asdb() { if [ "$(id -u)" = 0 ]; then su postgres -s /bin/bash -c "$1"; else bash -c "$1"; fi; }
secret() { [ -s "$BSV_HOME/secrets/$1" ] || eval "$2" > "$BSV_HOME/secrets/$1"; }
secret django "openssl rand -hex 32"; secret db "openssl rand -hex 16"; secret ai "$PY -c 'from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())'"
secret pw 'echo "Aa1!$(openssl rand -hex 12)"'
[ -s "$BSV_HOME/secrets/tls.crt" ] || openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=localhost \
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" -keyout "$BSV_HOME/secrets/tls.key" -out "$BSV_HOME/secrets/tls.crt" 2>/dev/null
export DJANGO_SETTINGS_MODULE=validation.bsv_settings DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1 \
  DJANGO_SECRET_KEY_FILE=$BSV_HOME/secrets/django POSTGRES_PASSWORD_FILE=$BSV_HOME/secrets/db POSTGRES_HOST=127.0.0.1 \
  POSTGRES_PORT=$BSV_DBPORT BIDSUITE_AI_KEY_FILE=$BSV_HOME/secrets/ai BIDSUITE_FILES_ROOT=$BSV_HOME/files \
  BIDSUITE_SCAN_ADDRESS=127.0.0.1:$BSV_SCANPORT BIDSUITE_SECURITY_PROFILE=Standard BIDSUITE_SIGNIN_MODE=local \
  BIDSUITE_LOCKOUT_FAILURES=3 BIDSUITE_SESSION_IDLE_MINUTES=60 BIDSUITE_SESSION_END_MINUTES=480 PYTHONPATH=$REPO
startdb() {
  local d=$BSV_HOME/pg
  if [ ! -s "$d/PG_VERSION" ]; then
    mkdir -p "$d"; chmod 755 "$BSV_HOME"; [ "$(id -u)" = 0 ] && chown postgres "$d"
    asdb "$PGBIN/initdb -D $d -U postgres -A trust --locale=C.UTF-8 -E UTF8 >/dev/null"
  fi
  asdb "$PGBIN/pg_ctl -D $d -w -o '-p $BSV_DBPORT -k /tmp -c listen_addresses=127.0.0.1' -l /tmp/bsv-pg-$BSV_DBPORT.log start >/dev/null"
  psql -h 127.0.0.1 -p $BSV_DBPORT -U postgres -tc "select 1 from pg_roles where rolname='bidsuite'" | grep -q 1 || {
    psql -h 127.0.0.1 -p $BSV_DBPORT -U postgres -qc "create role bidsuite login createdb password '$(cat $BSV_HOME/secrets/db)'"
    psql -h 127.0.0.1 -p $BSV_DBPORT -U postgres -qc "create database bidsuite owner bidsuite"; }
}
startscan() {
  # Real clamd with one local signature: the public EICAR anti-malware test string.
  printf 'BSV-EICAR-Test:0:*:%s\n' "$(printf 'EICAR-STANDARD-ANTIVIRUS-TEST-FILE' | od -An -tx1 | tr -d ' \n')" > "$BSV_HOME/clamdb/bsv.ndb"
  cat > "$BSV_HOME/clamd.conf" <<C
TCPSocket $BSV_SCANPORT
TCPAddr 127.0.0.1
DatabaseDirectory $BSV_HOME/clamdb
PidFile $BSV_HOME/clamd.pid
LogFile $BSV_HOME/log/clamd.log
StreamMaxLength 100M
Foreground yes
C
  nohup setsid clamd -c "$BSV_HOME/clamd.conf" > "$BSV_HOME/log/clamd.out" 2>&1 & }
startweb() { cd "$REPO"; nohup setsid "$PY" -m gunicorn --bind 127.0.0.1:$BSV_PORT --certfile "$BSV_HOME/secrets/tls.crt" --keyfile "$BSV_HOME/secrets/tls.key" \
    --timeout 330 --worker-class gthread --threads 16 --pid "$BSV_HOME/web.pid" --access-logfile "$BSV_HOME/log/access.log" \
    app.config.wsgi:application > "$BSV_HOME/log/web.log" 2>&1 & }
startworker() { cd "$REPO"; BIDSUITE_PROCESS=worker nohup setsid "$PY" manage.py run_worker > "$BSV_HOME/log/worker.log" 2>&1 & echo $! > "$BSV_HOME/worker.pid"; }
waitweb() { for _ in $(seq 60); do curl -sk "https://localhost:$BSV_PORT/healthz" 2>/dev/null | grep -q ok && return 0; sleep 0.5; done; echo "web did not start"; tail "$BSV_HOME/log/web.log"; return 1; }
kpid() { [ -s "$1" ] && kill "${2:--TERM}" "$(cat "$1")" 2>/dev/null || true; }
case ${1:-} in
  up) [ -s "$BSV_HOME/pg/postmaster.pid" ] || startdb
      cd "$REPO"; "$PY" manage.py migrate --noinput > "$BSV_HOME/log/migrate.log"
      "$PY" manage.py seed_library >> "$BSV_HOME/log/migrate.log" 2>&1 || true; "$PY" manage.py seed_forms >> "$BSV_HOME/log/migrate.log" 2>&1 || true
      startscan; startweb; startworker; waitweb; echo "up: https://localhost:$BSV_PORT" ;;
  down) kpid "$BSV_HOME/web.pid"; kpid "$BSV_HOME/worker.pid"; kpid "$BSV_HOME/clamd.pid"; [ -d "$BSV_HOME/pg" ] && asdb "$PGBIN/pg_ctl -D $BSV_HOME/pg -m fast stop" >/dev/null 2>&1 || true ;;
  reset) "$0" down; rm -rf "$BSV_HOME" ;;
  kill-web) kpid "$BSV_HOME/web.pid" -KILL; pkill -KILL -f "[g]unicorn --bind 127.0.0.1:$BSV_PORT" || true; sleep 1; rm -f "$BSV_HOME/web.pid" ;;
  restart-web) "$0" kill-web; startweb; waitweb ;;
  start-web) startweb; waitweb ;;
  start-worker) kpid "$BSV_HOME/worker.pid"; startworker ;;
  stop-db) asdb "$PGBIN/pg_ctl -D $BSV_HOME/pg -m immediate stop" >/dev/null ;;
  start-db) startdb ;;
  stop-scan) kpid "$BSV_HOME/clamd.pid" ;;
  start-scan) startscan ;;
  save|restore) # keep or bring back a named copy of the whole state (database, files, sign-ins)
      N=${2:?name}; Q="psql -h 127.0.0.1 -p $BSV_DBPORT -U postgres -qc"
      kpid "$BSV_HOME/web.pid"; kpid "$BSV_HOME/worker.pid"; sleep 1
      if [ "$1" = save ]; then $Q "drop database if exists snap_$N with (force)"; $Q "select pg_terminate_backend(pid) from pg_stat_activity where datname='bidsuite'" >/dev/null; $Q "create database snap_$N template bidsuite owner bidsuite"
        rm -rf "$BSV_HOME/snap_$N"; mkdir "$BSV_HOME/snap_$N"; cp -a "$BSV_HOME/files" "$BSV_HOME/snap_$N/"; cp "$BSV_HOME"/*.pkl "$BSV_HOME/snap_$N/" 2>/dev/null || true
      else $Q "drop database if exists bidsuite with (force)"; $Q "create database bidsuite template snap_$N owner bidsuite"
        rm -rf "$BSV_HOME/files"; cp -a "$BSV_HOME/snap_$N/files" "$BSV_HOME/"; cp "$BSV_HOME/snap_$N"/*.pkl "$BSV_HOME/" 2>/dev/null || true; fi
      startweb; startworker; waitweb ;;
  manage) shift; cd "$REPO"; exec "$PY" manage.py "$@" ;;
  *) sed -n 2,6p "$0" ;;
esac
