#!/usr/bin/env bash
# Acceptance suite: each iteration's criteria, against a running stack.
#
#   docker compose up -d
#   docker compose run --rm tools scripts/acceptance.sh              # all criteria
#   docker compose run --rm tools scripts/acceptance.sh -g "criterion 8"
#   docker compose run --rm tools scripts/acceptance.sh -g "iteration 2"
#
# The browser must reach the web client at FLOORMESH_E2E_BASE_URL. With a shared
# Playwright server (PW_TEST_CONNECT_WS_ENDPOINT), give the address that server
# can reach; otherwise install a browser in the container first:
#   npx playwright install --with-deps chromium
set -euo pipefail
cd "$(dirname "$0")/../frontend"
exec npx playwright test "$@"
