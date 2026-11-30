#!/usr/bin/env bash
# Run every quality gate that CI runs, backend and frontend.
#
# Inside the dev container (recommended, nothing to install on the host):
#   docker compose run --rm tools scripts/check.sh
# Natively, it needs uv and Node.js on PATH plus installed dependencies.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"

step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

cd "$root/backend"
step "backend: ruff check";      uv run ruff check .
step "backend: ruff format";     uv run ruff format --check .
step "backend: mypy";            uv run mypy
step "backend: import contracts"; uv run lint-imports
step "backend: pytest";          uv run pytest -m "not performance"
# Tests that time code, through the machine's queue of performance tests if it has one.
# FLOORMESH_PERFORMANCE=skip leaves them out where time is shared with strangers' jobs (a
# hosted runner): their budgets of tens of milliseconds would measure the neighbours.
if [[ ${FLOORMESH_PERFORMANCE:-run} == skip ]]; then
  step "backend: performance";   echo "skipped (FLOORMESH_PERFORMANCE=skip)"
else
  step "backend: performance";   "$root/scripts/perf-slot.sh" backend-performance \
                                   uv run pytest -m performance
fi

cd "$root/frontend"
step "frontend: lint";           npm run --silent lint
step "frontend: format";         npm run --silent format:check
step "frontend: type-check";     npm run --silent type-check
step "frontend: test";           npm run --silent test
step "frontend: build";          npm run --silent build-only

# The agent service (agent/, ADR-0071), in a virtual environment of its own.
cd "$root/agent"
export UV_PROJECT_ENVIRONMENT=/opt/agent-venv
step "agent: dependencies";      uv sync --frozen --quiet
step "agent: ruff check";        uv run --frozen ruff check .
step "agent: ruff format";       uv run --frozen ruff format --check .
step "agent: mypy";              uv run --frozen mypy
step "agent: pytest";            uv run --frozen pytest

printf '\n\033[1;32mAll checks passed.\033[0m\n'
