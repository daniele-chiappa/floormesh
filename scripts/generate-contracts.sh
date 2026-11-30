#!/usr/bin/env bash
# Regenerate the shared contracts: backend models -> JSON Schema -> TypeScript.
#
#   docker compose run --rm tools scripts/generate-contracts.sh
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"

(cd "$root/backend" && uv run python -m floormesh.contracts ../contracts/floormesh.schema.json \
  --documents ../contracts/documents.schema.json --presets ../contracts/presets.json \
  --phrases ../contracts/phrases.json --connector-fields ../contracts/connector-fields.json)
(cd "$root/backend" && uv run python -m floormesh.api.graphql ../contracts/floormesh.graphql)
(cd "$root/backend" && uv run python -m floormesh.api.mcp.reference ../docs/mcp-tools.md)
(cd "$root/frontend" && npm run --silent generate:contracts)

echo "Contracts regenerated in contracts/ (JSON Schema bundles, presets, GraphQL SDL), docs/mcp-tools.md, frontend/packages/contracts/ and frontend/src/generated/"
