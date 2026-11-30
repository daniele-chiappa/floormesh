#!/bin/sh
# Signing in with external access tokens in development (deploy/dev/token-service/
# README.md, ADR 0034): starts the `jwt` profile's token service, then the backend again
# trusting its tokens. Keycloak, when it runs (scripts/dev-sso.sh), stays the backend's
# identity provider too. The service also serves the example intranet (examples/intranet),
# whose origin FloorMesh then trusts to embed it (docs/embedding.md). Browsers must reach
# this machine as FLOORMESH_DEV_HOST (localhost by default), and the token service as
# FLOORMESH_TOKEN_SERVICE_HOST (the same by default; CI's front, deploy/ci/site.conf, is
# another). `docker compose up -d backend` goes back to passwords only.
# FLOORMESH_COMPOSE runs another stack (CI's).
set -eu
cd "$(dirname "$0")/.."

# A setting from the environment, else from deploy/.env (as Compose reads it), else $2.
setting() {
  eval "value=\${$1:-}"
  if [ -z "$value" ] && [ -f deploy/.env ]; then
    value=$(sed -n "s/^$1=//p" deploy/.env | tail -n 1)
  fi
  printf '%s' "${value:-$2}"
}
FLOORMESH_DEV_HOST=$(setting FLOORMESH_DEV_HOST localhost)
FLOORMESH_TOKEN_SERVICE_HOST=$(setting FLOORMESH_TOKEN_SERVICE_HOST "$FLOORMESH_DEV_HOST")
FLOORMESH_TOKEN_SERVICE_PORT=$(setting FLOORMESH_TOKEN_SERVICE_PORT 8190)
TOKEN_SERVICE="http://$FLOORMESH_TOKEN_SERVICE_HOST:$FLOORMESH_TOKEN_SERVICE_PORT"
FLOORMESH_JWT_ISSUERS=$(cat <<JSON
[
  {
    "name": "dev-jwt",
    "issuer": "$TOKEN_SERVICE",
    "audiences": ["floormesh"],
    "jwks_url": "http://token-service:8000/.well-known/jwks.json",
    "email_verified": true,
    "group_teams": {
      "floormesh-editors": ["Editors"],
      "floormesh-operators": ["Operators"],
      "floormesh-viewers": ["Viewers"]
    },
    "admin_groups": ["floormesh-admins"],
    "login": {
      "url": "http://token-service:8000/auth/login",
      "label": "Token service (development)"
    }
  }
]
JSON
)
# The example intranet, served by the token service.
FLOORMESH_ALLOWED_ORIGINS="$TOKEN_SERVICE"
export FLOORMESH_DEV_HOST FLOORMESH_TOKEN_SERVICE_HOST FLOORMESH_TOKEN_SERVICE_PORT
export FLOORMESH_JWT_ISSUERS FLOORMESH_ALLOWED_ORIGINS
# For scripts/dev-sso.sh, which keeps the token service when it runs.
if [ "${1:-}" = --print-issuers ]; then
  printf '%s\n' "$FLOORMESH_JWT_ISSUERS"
  exit 0
fi
if [ "${1:-}" = --print-origins ]; then
  printf '%s\n' "$FLOORMESH_ALLOWED_ORIGINS"
  exit 0
fi

compose=${FLOORMESH_COMPOSE:-docker compose}
# Keycloak running: keep it, as scripts/dev-sso.sh configures it.
if [ -n "$($compose --profile sso ps --status running --quiet keycloak 2>/dev/null)" ]; then
  FLOORMESH_OIDC_PROVIDERS=$(scripts/dev-sso.sh --print-providers)
  export FLOORMESH_OIDC_PROVIDERS
fi
$compose --profile jwt up -d --wait token-service
# The web client too: starting it later without these variables would start the backend
# again, without the issuer (it depends on the backend).
$compose up -d --wait backend frontend
echo "Token service: $TOKEN_SERVICE (issuer dev-jwt)."
echo "POST /auth/login as jwt-editor, jwt-operator, jwt-viewer, jwt-admin or jwt-nobody,"
echo "password floormesh; send its access_token to FloorMesh as Authorization: Bearer."
echo "The example intranet embeds FloorMesh: $TOKEN_SERVICE/"
