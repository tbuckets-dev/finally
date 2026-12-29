#!/usr/bin/env bash
# Stop and remove the FinAlly container (macOS/Linux). Idempotent.
# The finally-data volume is kept, so portfolio data persists.
# To wipe data as well: docker volume rm finally-data

set -euo pipefail

CONTAINER="finally"

if ! command -v docker >/dev/null 2>&1; then
    echo "Error: docker is not installed or not on PATH." >&2
    exit 1
fi

if docker container inspect "$CONTAINER" >/dev/null 2>&1; then
    docker rm -f "$CONTAINER" >/dev/null
    echo "FinAlly stopped (data kept in the 'finally-data' volume)."
else
    echo "FinAlly is not running."
fi
