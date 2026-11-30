#!/bin/sh
# Bring the dependency volumes in line with the lockfiles, then run the command.
#
# FLOORMESH_SYNC selects what to sync: "backend", "frontend" or "all" (default).
# Syncs are serialised with flock because several dev containers share the
# same volumes.
set -eu

sync="${FLOORMESH_SYNC:-all}"
lock=/home/dev/.npm/.floormesh-sync.lock

sync_backend() {
    [ -f /workspace/backend/uv.lock ] || return 0
    (cd /workspace/backend && flock "$lock" uv sync --locked --quiet)
}

sync_frontend() {
    lockfile=/workspace/frontend/package-lock.json
    stamp=/workspace/frontend/node_modules/.package-lock.json
    [ -f "$lockfile" ] || return 0
    if [ ! -f "$stamp" ] || [ "$lockfile" -nt "$stamp" ]; then
        (cd /workspace/frontend && flock "$lock" npm ci --no-audit --no-fund --loglevel=error)
    fi
}

case "$sync" in
    backend) sync_backend ;;
    frontend) sync_frontend ;;
    all) sync_backend && sync_frontend ;;
    none) ;;
    *) echo "unknown FLOORMESH_SYNC value: $sync" >&2; exit 2 ;;
esac

exec "$@"
