#!/usr/bin/env bash
# Start FinAlly in Docker (macOS/Linux). Idempotent: safe to run repeatedly.
#
# Usage: scripts/start_mac.sh [--build] [--no-open]
#   --build    force a rebuild of the image (and recreate the container)
#   --no-open  don't open the browser
# Env overrides: FINALLY_PORT (default 8000)

set -euo pipefail

IMAGE="finally"
CONTAINER="finally"
VOLUME="finally-data"
PORT="${FINALLY_PORT:-8000}"
URL="http://localhost:${PORT}"

FORCE_BUILD=0
OPEN_BROWSER=1
for arg in "$@"; do
    case "$arg" in
        --build) FORCE_BUILD=1 ;;
        --no-open) OPEN_BROWSER=0 ;;
        -h|--help)
            sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *)
            echo "Unknown option: $arg (try --help)" >&2
            exit 2
            ;;
    esac
done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if ! command -v docker >/dev/null 2>&1; then
    echo "Error: docker is not installed or not on PATH." >&2
    exit 1
fi
if ! docker info >/dev/null 2>&1; then
    echo "Error: the Docker daemon is not running. Start Docker Desktop and try again." >&2
    exit 1
fi

ENV_ARGS=()
if [[ -f .env ]]; then
    ENV_ARGS=(--env-file .env)
else
    echo "Warning: no .env file found in $ROOT." >&2
    echo "         The app will run, but AI chat needs OPENROUTER_API_KEY." >&2
    echo "         Copy .env.example to .env and add your key, or set LLM_MOCK=true for mock replies." >&2
fi

# Build the image if it is missing or a rebuild was requested.
REBUILT=0
if [[ $FORCE_BUILD -eq 1 ]] || ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "Building image '$IMAGE'..."
    docker build -t "$IMAGE" .
    REBUILT=1
fi

# Already running with the current image? Nothing to do.
running="$(docker ps -q --filter "name=^/${CONTAINER}$")"
if [[ -n "$running" && $REBUILT -eq 0 ]]; then
    echo "FinAlly is already running at $URL"
else
    # Remove a stopped (or outdated) container so it is recreated with the current image and .env.
    if docker container inspect "$CONTAINER" >/dev/null 2>&1; then
        docker rm -f "$CONTAINER" >/dev/null
    fi
    echo "Starting container '$CONTAINER'..."
    # ${arr[@]+...} keeps `set -u` happy on bash 3.2 (macOS) when the array is empty.
    docker run -d \
        --name "$CONTAINER" \
        -p "${PORT}:8000" \
        -v "${VOLUME}:/app/db" \
        ${ENV_ARGS[@]+"${ENV_ARGS[@]}"} \
        -e DB_PATH=/app/db/finally.db \
        --restart unless-stopped \
        "$IMAGE" >/dev/null

    printf "Waiting for the app to become healthy"
    healthy=0
    for _ in $(seq 1 30); do
        if curl -fsS "$URL/api/health" >/dev/null 2>&1; then
            healthy=1
            break
        fi
        printf "."
        sleep 1
    done
    echo
    if [[ $healthy -eq 0 ]]; then
        echo "Warning: the app did not answer on $URL/api/health within 30s." >&2
        echo "         Check the logs with: docker logs $CONTAINER" >&2
    fi
fi

echo "FinAlly: $URL"

if [[ $OPEN_BROWSER -eq 1 ]]; then
    if command -v open >/dev/null 2>&1; then
        open "$URL" >/dev/null 2>&1 || true
    elif command -v xdg-open >/dev/null 2>&1; then
        xdg-open "$URL" >/dev/null 2>&1 || true
    fi
fi
