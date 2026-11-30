#!/bin/sh
# Signing in through Keycloak in development (deploy/dev/keycloak/README.md): starts the
# `sso` profile's Keycloak, then the backend again with it as its identity provider.
# Browsers must reach this machine as FLOORMESH_DEV_HOST (localhost by default).
# `docker compose up -d backend` goes back to passwords only. FLOORMESH_COMPOSE runs
# another stack (CI's: `docker compose -p floormesh-e2e -f ... -f deploy/ci/compose.yaml`).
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
FLOORMESH_KEYCLOAK_PORT=$(setting FLOORMESH_KEYCLOAK_PORT 8180)
realm="floormesh-demo"
FLOORMESH_OIDC_PROVIDERS=$(cat <<JSON
[
  {
    "name": "keycloak",
    "label": "Keycloak (development)",
    "issuer": "http://$FLOORMESH_DEV_HOST:$FLOORMESH_KEYCLOAK_PORT/realms/$realm",
    "discovery_url": "http://keycloak:8080/realms/$realm/.well-known/openid-configuration",
    "client_id": "floormesh",
    "client_secret": "floormesh-dev-only",
    "group_teams": {
      "/plant/editors": ["Editors"],
      "/plant/operators": ["Operators"],
      "/plant/viewers": ["Viewers"]
    },
    "admin_groups": ["/floormesh-admins"]
  }
]
JSON
)
export FLOORMESH_DEV_HOST FLOORMESH_KEYCLOAK_PORT FLOORMESH_OIDC_PROVIDERS
# For scripts/dev-jwt.sh, which keeps Keycloak when it runs.
if [ "${1:-}" = --print-providers ]; then
  printf '%s\n' "$FLOORMESH_OIDC_PROVIDERS"
  exit 0
fi

compose=${FLOORMESH_COMPOSE:-docker compose}
# The token service running (scripts/dev-jwt.sh): keep trusting its tokens.
if [ -n "$($compose --profile jwt ps --status running --quiet token-service 2>/dev/null)" ]; then
  FLOORMESH_JWT_ISSUERS=$(scripts/dev-jwt.sh --print-issuers)
  FLOORMESH_ALLOWED_ORIGINS=$(scripts/dev-jwt.sh --print-origins)
  export FLOORMESH_JWT_ISSUERS FLOORMESH_ALLOWED_ORIGINS
fi
$compose --profile sso up -d --wait keycloak
# The web client too: starting it later without these variables would start the backend
# again, without Keycloak (it depends on the backend).
$compose up -d --wait backend frontend
echo "Keycloak: http://$FLOORMESH_DEV_HOST:$FLOORMESH_KEYCLOAK_PORT (admin / admin)."
echo "Sign in with Keycloak (development) on the sign-in page: sso-editor, sso-operator,"
echo "sso-viewer or sso-admin, password floormesh."
