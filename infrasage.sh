#!/usr/bin/env bash
# Run from any directory; all project paths resolve relative to this file.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
usage() {
    cat <<'HELP'
Usage: ./infrasage.sh [setup|start|investigate|watch|status|stop|serve|help] [OPTIONS]
  setup        Install Python dependencies and build the Docker TCP probe image.
  start        Create/start the owned Voting App, verify a vote, then investigate.
  investigate  Run one investigation against the existing app, without restarting it.
  watch        Read-only watchdog: investigate when an owned container fails.
  status       Show owned container states and Voting App URLs.
  stop         Remove the owned Voting App containers, networks and volumes.
  serve        Launch the prototype web console.
  help         Show this help.
Options for start/investigate/watch:
  --max-attempts N            Maximum diagnostic attempts (default 8).
  --confidence-threshold P    Posterior required to diagnose, in (0, 1] (default 0.80).
  --policy NAME               ratio (default), information_gain, weighted or fixed.
Options for watch:
  --interval S                Event window and fallback poll interval (default 5).
  --cooldown S                Delay before an identical failure is re-investigated (default 30).
  --once | --max-cycles N     Stop after one or N monitoring cycles.
  --agent                     Also ask the chat agent about each incident (needs an LLM provider).
Options for serve:
  --host HOST                HTTP bind address (default 127.0.0.1).
  --port PORT                HTTP port (default 8000).
  Other options are passed to uvicorn.
Other applications (--app NAME comes first; serve and watch then run on that app):
  ./infrasage.sh --app flask-mysql start|stop|status|investigate|restore|serve|watch
  ./infrasage.sh --app flask-mysql inject SCENARIO --allow-fault-injection
  ./infrasage.sh --app compose start --file PATH [--name NAME]   any Docker Compose project
  ./infrasage.sh --app compose adopt --project P --file PATH     watch a running one, read-only
  ./infrasage.sh --app compose investigate|status|stop|restore|serve|watch
  ./infrasage.sh --app compose inject stop|freeze|detach SERVICE --allow-fault-injection
Default: start. Requires Python 3.12+, Docker Engine and Docker Compose v2.
HELP
}
if [[ "${1:-}" == --app ]]; then
    APP="${2:-}"
    case "$APP" in
        voting-app|flask-mysql|compose) export INFRASAGE_APP="$APP" ;;
        *) echo "Unknown application: ${APP:-none}. Choose voting-app, flask-mysql or compose." >&2; exit 2 ;;
    esac
    shift 2
    if [[ "$APP" != voting-app && "${1:-}" != serve && "${1:-}" != watch ]]; then
        [[ -x .venv/bin/python ]] || { echo 'Run ./infrasage.sh setup first.' >&2; exit 1; }
        docker info >/dev/null || { echo 'Docker is unavailable. Start Docker and check your Docker permissions.' >&2; exit 1; }
        case "$APP" in
            flask-mysql) exec .venv/bin/python scripts/flask_mysql_lab.py "$@" ;;
            compose) exec .venv/bin/python scripts/compose_app_lab.py "$@" ;;
        esac
    fi
fi
ACTION="${1:-start}"
case "$ACTION" in
    help|-h|--help) usage; exit 0 ;;
    start|investigate|watch|serve) ;;
    setup|status|stop) if (( $# > 1 )); then usage >&2; exit 2; fi ;;
    *) usage >&2; exit 2 ;;
esac
OPTIONS=("${@:2}")
if [[ "$ACTION" == serve ]]; then
    [[ -x .venv/bin/python ]] || { echo 'Install requirements.txt into .venv first.' >&2; exit 1; }
    .venv/bin/python -c 'import fastapi, uvicorn' \
        || { echo 'Run ./infrasage.sh setup to install the web console dependencies.' >&2; exit 1; }
    exec .venv/bin/python -m uvicorn backend.main:app "${OPTIONS[@]}"
fi
command -v docker >/dev/null || { echo 'Install Docker Engine and Docker Compose v2 first.' >&2; exit 1; }
docker info >/dev/null || { echo 'Docker is unavailable. Start Docker and check your Docker permissions.' >&2; exit 1; }
if [[ "$ACTION" == setup ]]; then
    command -v python3 >/dev/null || { echo 'Install Python 3.12+ with venv support first.' >&2; exit 1; }
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else "Python 3.12+ is required")'
    docker compose version >/dev/null
    if [[ ! -x .venv/bin/python ]]; then python3 -m venv .venv; fi
    .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python scripts/build_tcp_probe_image.py
    echo 'Setup complete. Next: ./infrasage.sh start'
    exit 0
fi
[[ -x .venv/bin/python ]] || { echo 'Run ./infrasage.sh setup first.' >&2; exit 1; }
.venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else "Python 3.12+ is required; recreate .venv with a supported Python and rerun setup")'
.venv/bin/python -c 'import docker, yaml, requests' || { echo 'Run ./infrasage.sh setup to install dependencies.' >&2; exit 1; }
if [[ "$ACTION" == start ]]; then
    docker compose version >/dev/null
    if [[ -f lab/voting-app-manifest.json ]]; then
        .venv/bin/python scripts/setup_voting_app_lab.py --refresh
    else
        .venv/bin/python scripts/setup_voting_app_lab.py --create
    fi
fi
if [[ "$ACTION" == watch ]]; then
    exec .venv/bin/python scripts/watch_voting_app.py "${OPTIONS[@]}"
fi
exec .venv/bin/python scripts/launch_voting_app.py "$ACTION" "${OPTIONS[@]}"
