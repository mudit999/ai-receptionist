#!/usr/bin/env bash
# One command to run the receptionist: Python environment, checks, ngrok tunnel
# and the server. Ctrl+C stops everything.
#
#   ./scripts/start.sh            normal run
#   ./scripts/start.sh --reload   restart the server on code changes
#                                 (a restart drops a call in progress)
set -uo pipefail

cd "$(dirname "$0")/.."
PORT=8000
NGROK_API="http://127.0.0.1:4040/api/tunnels"
mkdir -p logs

RELOAD=""
for arg in "$@"; do
  case "$arg" in
    --reload) RELOAD="--reload" ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)"; exit 1 ;;
  esac
done

ok()   { printf '  \033[32m✓\033[0m %s\n' "$1"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$1"; }
fail() { printf '  \033[31m✗\033[0m %s\n' "$1"; exit 1; }
step() { printf '\n\033[1m%s\033[0m\n' "$1"; }

NGROK_PID=""
cleanup() {
  if [[ -n "$NGROK_PID" ]] && kill -0 "$NGROK_PID" 2>/dev/null; then
    kill "$NGROK_PID" 2>/dev/null
    echo "  stopped ngrok"
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# ---------------------------------------------------------------- 1. Python
step "1. Python environment"
command -v uv >/dev/null || fail "uv is not installed. Install it with:  curl -LsSf https://astral.sh/uv/install.sh | sh"
uv sync --quiet || fail "uv sync failed (see the message above)"
ok "environment ready ($(uv run --quiet python --version))"

# ---------------------------------------------------------------- 2. Setup
step "2. Setup"
[[ -f .env ]] || fail ".env is missing. Create it with:  cp .env.example .env   then fill in the keys"
PUBLIC_URL=$(grep -E '^PUBLIC_BASE_URL=' .env | head -1 | cut -d= -f2- | sed 's/[[:space:]]*#.*//; s/[[:space:]]*$//; s#/*$##')
[[ -n "$PUBLIC_URL" ]] || fail "PUBLIC_BASE_URL is empty in .env (your ngrok address, e.g. https://xyz.ngrok-free.dev)"
ok "PUBLIC_BASE_URL = $PUBLIC_URL"
command -v ngrok >/dev/null || fail "ngrok is not installed. Install it with:  brew install ngrok   then  ngrok config add-authtoken <token>"
ok "ngrok installed"
if lsof -nP -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  fail "port $PORT is already in use (an old server?). Stop it first, e.g.:  kill $(lsof -tiTCP:$PORT -sTCP:LISTEN | head -1)"
fi
ok "port $PORT is free"

# ---------------------------------------------------------------- 3. LLMs
step "3. LLM check"
uv run --quiet python scripts/check_llms.py 2>/dev/null
case $? in
  0) ;;
  1) warn "main LLM is down: calls will run on the backup LLM only" ;;
  *) fail "no LLM is working, every call would hear the failure message. Fix the keys/models in .env" ;;
esac

# ---------------------------------------------------------------- 4. ngrok
step "4. ngrok tunnel"
tunnel_up() { curl -s -m 2 "$NGROK_API" 2>/dev/null | grep -q "\"public_url\":\"$PUBLIC_URL\""; }
if tunnel_up; then
  ok "already running for $PUBLIC_URL (reusing it; it keeps running after this script)"
else
  ngrok http $PORT --url="$PUBLIC_URL" --log=stdout > logs/ngrok.log 2>&1 &
  NGROK_PID=$!
  for _ in $(seq 1 30); do
    tunnel_up && break
    kill -0 "$NGROK_PID" 2>/dev/null || break
    sleep 0.5
  done
  if ! tunnel_up; then
    echo "  last lines of logs/ngrok.log:"; tail -5 logs/ngrok.log | sed 's/^/    /'
    fail "ngrok did not start (is the address in PUBLIC_BASE_URL yours, and is ngrok logged in?)"
  fi
  ok "tunnel up: $PUBLIC_URL → localhost:$PORT (log: logs/ngrok.log)"
fi

# ---------------------------------------------------------------- 5. Server
step "5. Server"
# Once the server answers locally, call the brain through the public URL.
# "401 bad api key" (or 400) means tunnel + server both work end to end.
(
  for _ in $(seq 1 40); do
    curl -s -m 1 -o /dev/null "http://127.0.0.1:$PORT/" && break
    sleep 0.5
  done
  code=$(curl -s -m 10 -o /dev/null -w '%{http_code}' -X POST "$PUBLIC_URL/llm/chat/completions" \
         -H 'Content-Type: application/json' -H 'Authorization: Bearer startup-check' -d '{"stream": false}')
  if [[ "$code" == "401" || "$code" == "400" ]]; then
    printf '\n  \033[32m✓ Ready: open http://localhost:%s\033[0m  (Ctrl+C stops everything)\n\n' "$PORT"
  else
    printf '\n  \033[31m✗ The brain is not reachable through %s (HTTP %s): calls would be silent.\033[0m\n\n' "$PUBLIC_URL" "$code"
  fi
) &

uv run uvicorn app.main:app --port $PORT $RELOAD
