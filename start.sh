#!/usr/bin/env bash
# Bring Silverlake up. Refuses to launch if the listener would bind beyond
# loopback, unless --lan names one private IPv4 address.
set -uo pipefail
cd "$(dirname "$0")"
source ./lib.sh

usage() {
  echo "usage: ./start.sh [-p PORT | --port PORT] [--services] [--real-ports] [--lan ADDRESS] [--auto-port]"
  echo "  Listens on 127.0.0.1, default port 5250. SILVERLAKE_PORT does the same."
  echo "  --services also starts the network services (HTTP Admin 2001, FTP 2121, host servers 4449 and 8476, the MYAPP web app 9080, and TLS ports when ./setup.sh made a certificate), loopback only."
  echo "  --lan ADDRESS listens on one private IPv4 address of this machine (10.x, 172.16-31.x, 192.168.x) instead of loopback, for a lab server reached over the LAN. Never 0.0.0.0, never a public address. The range is vulnerable on purpose: only do this on a network you trust. SILVERLAKE_HOST with SILVERLAKE_ALLOW_LAN=1 does the same."
  echo "  SILVERLAKE_SERVICES=1 does the same, and ./scenario.sh keeps it across its restart."
  echo "  --real-ports uses the real IBM i numbers where they differ (23, 992, 21, 990, 449, 22). Those are below 1024, so the account must be allowed to bind them (root, or a Linux sysctl, see docs/services.md). SILVERLAKE_REAL_PORTS=1 does the same. A SILVERLAKE_*_PORT you set yourself wins."
  echo "  --auto-port if the main port or a --services port is already taken, move to the next free one instead of stopping. SILVERLAKE_AUTO_PORT=1 does the same."
}

SERVICES_MARK="$STATE_DIR/services.on"
SERVICES="${SILVERLAKE_SERVICES:-}"
REAL_PORTS="${SILVERLAKE_REAL_PORTS:-}"
AUTO_PORT="${SILVERLAKE_AUTO_PORT:-}"
case "$AUTO_PORT" in ''|0|off|no) AUTO_PORT="" ;; *) AUTO_PORT=1 ;; esac

while [ $# -gt 0 ]; do
  case "$1" in
    -p|--port)
      [ $# -ge 2 ] || { bad "$1 needs a port number"; usage >&2; exit 2; }
      PORT="$2"; shift 2 ;;
    --port=*) PORT="${1#--port=}"; shift ;;
    --services) SERVICES=1; shift ;;
    --real-ports) REAL_PORTS=1; shift ;;
    --auto-port) AUTO_PORT=1; shift ;;
    --lan)
      [ $# -ge 2 ] || { bad "--lan needs an address"; usage >&2; exit 2; }
      HOST="$2"; LAN_OK=1; shift 2 ;;
    --lan=*) HOST="${1#--lan=}"; LAN_OK=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) bad "unknown option: $1"; usage >&2; exit 2 ;;
  esac
done
case "$REAL_PORTS" in
  ''|0|off|no) ;;
  *)
    # Only where nobody chose a port: 5250 becomes 23, and each service its real number unless one was set.
    [ "$PORT" != "5250" ] || PORT=23
    export SILVERLAKE_TLS_PORT="${SILVERLAKE_TLS_PORT:-992}" SILVERLAKE_FTP_PORT="${SILVERLAKE_FTP_PORT:-21}" \
           SILVERLAKE_FTP_TLS_PORT="${SILVERLAKE_FTP_TLS_PORT:-990}" SILVERLAKE_MAPPER_PORT="${SILVERLAKE_MAPPER_PORT:-449}" \
           SILVERLAKE_SSH_PORT="${SILVERLAKE_SSH_PORT:-22}" ;;
esac
case "$PORT" in
  ''|*[!0-9]*) bad "port must be a number, not '$PORT'"; exit 2 ;;
esac
{ [ "$PORT" -ge 1 ] && [ "$PORT" -le 65535 ]; } || { bad "port must be between 1 and 65535, not $PORT"; exit 2; }
export SILVERLAKE_PORT="$PORT" SILVERLAKE_HOST="$HOST"
[ -z "$LAN_OK" ] || export SILVERLAKE_ALLOW_LAN=1
mkdir -p "$STATE_DIR"
case "$SERVICES" in
  ''|0|off|no) SERVICES=""; rm -f "$SERVICES_MARK" ;;
  *) SERVICES=1; export SILVERLAKE_SERVICES=1; : >"$SERVICES_MARK" ;;
esac

[ -x .venv/bin/python ] || { bad "no .venv, run ./setup.sh first"; exit 1; }

info "bind guard"
assert_loopback_only || { bad "not starting"; exit 1; }
ok "listener binds to $HOST only"
case "$HOST" in 127.*|::1) ;; *) warn "serving on the LAN address $HOST: anyone who can reach it can attack this range (that is the point, but only on a network you trust)" ;; esac

if pid="$(running_pid)"; then
  warn "already running (pid $pid)"
  exit 0
fi

mkdir -p "$STATE_DIR"
picked=""
if port_in_use "$HOST" "$PORT"; then
  if [ -n "$AUTO_PORT" ]; then
    new=$(next_free_port "$HOST" "$((PORT + 1))") || { bad "no free port found above $PORT"; exit 1; }
    warn "port $PORT is already in use, using $new instead"
    PORT="$new"; export SILVERLAKE_PORT="$PORT"
  else
    bad "port $PORT is already in use. Pick another: ./start.sh --port $((PORT + 1)), or run with --auto-port"
    exit 1
  fi
fi
picked="$PORT"
if [ -n "$SERVICES" ]; then
  TLS_DIR="${SILVERLAKE_TLS_DIR:-.tls}"
  TLS_ON=""; [ -f "$TLS_DIR/cert.pem" ] && [ -f "$TLS_DIR/key.pem" ] && TLS_ON=1
  specs=()
  if [ -n "$TLS_ON" ]; then
    specs+=("5250 TLS:SILVERLAKE_TLS_PORT:5992" "HTTP Admin TLS:SILVERLAKE_HTTPADMIN_TLS_PORT:2010" "FTP TLS:SILVERLAKE_FTP_TLS_PORT:2990" "Sign-on TLS:SILVERLAKE_SIGNON_TLS_PORT:9476")
  fi
  specs+=("HTTP Admin:SILVERLAKE_HTTPADMIN_PORT:2001" "FTP:SILVERLAKE_FTP_PORT:2121" "Host server mapper:SILVERLAKE_MAPPER_PORT:4449" "Sign-on server:SILVERLAKE_SIGNON_PORT:8476" "MYAPP:SILVERLAKE_MYAPP_PORT:9080" "ssh:SILVERLAKE_SSH_PORT:2222")
  for spec in "${specs[@]}"; do
    IFS=: read -r svc svc_var svc_default <<<"$spec"
    svc_port="${!svc_var:-$svc_default}"
    while port_in_use "$HOST" "$svc_port" || [[ " $picked " == *" $svc_port "* ]]; do
      if [ -n "$AUTO_PORT" ]; then
        new=$(next_free_port "$HOST" "$((svc_port + 1))" "$picked") || { bad "no free port found above $svc_port for $svc"; exit 1; }
        warn "port $svc_port ($svc) is already in use, using $new instead"
        svc_port="$new"
      else
        bad "port $svc_port ($svc) is already in use. Set $svc_var to another, or run with --auto-port"
        exit 1
      fi
    done
    export "$svc_var=$svc_port"
    picked="$picked $svc_port"
  done
fi
info "starting on $HOST:$PORT"
# Remembered so scenario.sh, reset.sh and status.sh keep the same address. Written only once we really start.
case "$HOST" in 127.*|::1) rm -f "$STATE_DIR/lan.host" ;; *) printf '%s' "$HOST" >"$STATE_DIR/lan.host" ;; esac
nohup .venv/bin/python -m silverlake >"$LOG_FILE" 2>&1 &
echo $! >"$PID_FILE"

# Wait for our own process to say it is listening. Watching for the PID alone misses a crash
# that lands after a short sleep, and probing the port alone can be fooled by something else
# already holding it.
listening=""
for _ in $(seq 1 50); do
  running_pid >/dev/null || break
  if grep -q "listening on" "$LOG_FILE" 2>/dev/null; then
    listening=yes
    break
  fi
  sleep 0.1
done

if [ -n "$listening" ]; then
  ok "Silverlake is up"
  echo "  5250 sign-on   $HOST:$PORT   (tn5250 $HOST:$PORT)"
  [ -n "$SERVICES" ] && echo "  HTTP Admin     $HOST:${SILVERLAKE_HTTPADMIN_PORT:-2001}   (http://$HOST:${SILVERLAKE_HTTPADMIN_PORT:-2001}/HTTPAdmin)"
  [ -n "$SERVICES" ] && echo "  FTP            $HOST:${SILVERLAKE_FTP_PORT:-2121}   (ftp $HOST ${SILVERLAKE_FTP_PORT:-2121})"
  [ -n "$SERVICES" ] && echo "  MYAPP web app  $HOST:${SILVERLAKE_MYAPP_PORT:-9080}   (http://$HOST:${SILVERLAKE_MYAPP_PORT:-9080}/MYAPP)"
  if [ -n "$SERVICES" ] && [ -f "${SILVERLAKE_TLS_DIR:-.tls}/cert.pem" ]; then
    echo "  TLS            5250 $HOST:${SILVERLAKE_TLS_PORT:-5992}, console $HOST:${SILVERLAKE_HTTPADMIN_TLS_PORT:-2010}, FTP $HOST:${SILVERLAKE_FTP_TLS_PORT:-2990} (implicit), sign-on $HOST:${SILVERLAKE_SIGNON_TLS_PORT:-9476}"
  elif [ -n "$SERVICES" ]; then
    echo "  TLS            off, no certificate (run ./setup.sh)"
  fi
  if [ -n "$SERVICES" ] && .venv/bin/python -c "import asyncssh" 2>/dev/null; then
    echo "  ssh            $HOST:${SILVERLAKE_SSH_PORT:-2222}   (ssh -p ${SILVERLAKE_SSH_PORT:-2222} STUDENT@$HOST)"
  elif [ -n "$SERVICES" ]; then
    echo "  ssh            off, asyncssh not installed (run ./setup.sh --ssh)"
  fi
  [ -n "$SERVICES" ] && echo "  Host servers   $HOST:${SILVERLAKE_MAPPER_PORT:-4449} (mapper), $HOST:${SILVERLAKE_SIGNON_PORT:-8476} (sign-on)"
  echo "  logs:          $LOG_FILE"
  echo "  reset to seed: ./reset.sh"
else
  bad "did not start listening on $HOST:$PORT, see $LOG_FILE"
  tail -n 5 "$LOG_FILE" >&2
  if pid="$(running_pid)"; then kill "$pid" 2>/dev/null; fi
  rm -f "$PID_FILE"
  exit 1
fi
