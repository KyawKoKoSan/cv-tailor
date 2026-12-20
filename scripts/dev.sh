#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

COMPOSE=(docker compose -f compose.yaml -f compose.dev.yaml)

usage() {
  cat <<'EOF'
Usage: ./scripts/dev.sh [command]

Commands:
  up       Build and start the watched development stack (default)
  down     Stop and remove containers without deleting data volumes
  logs     Follow logs from all services (optionally specify services)
  ps       Show development service status
  help     Show this help

Set FRONTEND_PORT to change the host port, for example:
  FRONTEND_PORT=5174 ./scripts/dev.sh up
EOF
}

command="${1:-up}"
if [[ "$#" -gt 0 ]]; then
  shift
fi

if [[ "$command" == "help" || "$command" == "-h" || "$command" == "--help" ]]; then
  usage
  exit 0
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is required. Install Docker Desktop and try again." >&2
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  echo "The Docker daemon is unavailable. Start Docker Desktop and try again." >&2
  exit 1
fi

if [[ ! -f "$ROOT_DIR/.env" ]]; then
  echo "Missing .env. Copy .env.example to .env and configure LLM_API_KEY first." >&2
  exit 1
fi

case "$command" in
  up)
    if [[ "$#" -gt 0 ]]; then
      echo "The up command does not accept extra arguments." >&2
      usage >&2
      exit 2
    fi
    compose_up_help="$(docker compose up --help 2>&1)"
    if [[ "$compose_up_help" != *"--watch"* ]]; then
      echo "Docker Compose Watch is unavailable. Update Docker Compose to v2.22 or newer." >&2
      exit 1
    fi
    "${COMPOSE[@]}" up --build --watch
    ;;
  down)
    if [[ "$#" -gt 0 ]]; then
      echo "The down command does not accept extra arguments." >&2
      usage >&2
      exit 2
    fi
    "${COMPOSE[@]}" down
    ;;
  logs)
    "${COMPOSE[@]}" logs --follow "$@"
    ;;
  ps)
    if [[ "$#" -gt 0 ]]; then
      echo "The ps command does not accept extra arguments." >&2
      usage >&2
      exit 2
    fi
    "${COMPOSE[@]}" ps
    ;;
  *)
    echo "Unknown command: $command" >&2
    usage >&2
    exit 2
    ;;
esac
