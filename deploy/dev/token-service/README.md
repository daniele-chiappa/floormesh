# A token service for development

The `jwt` profile of the development stack runs `token_service.py`. It is a small
service that issues signed access tokens the way an intranet's identity service
does, so that signing in with external tokens
([ADR-0034](../../../docs/adr/0034-external-json-web-tokens.md)) can be tried and
tested. From the repository root:

```sh
scripts/dev-jwt.sh                                    # browsers at http://localhost:5173
FLOORMESH_DEV_HOST=192.168.1.20 scripts/dev-jwt.sh    # browsers reach the host at this address
```

It starts the service on port 8190 (`FLOORMESH_TOKEN_SERVICE_PORT`), then starts
the backend again trusting its tokens (`FLOORMESH_JWT_ISSUERS`, issuer `dev-jwt`)
and signing its accounts in on the sign-in page (*With your Token service
(development) account*).
When Keycloak runs (`scripts/dev-sso.sh`), it stays the backend's identity
provider too, whichever script ran last. `docker compose up -d backend` goes back
to passwords only; `docker compose --profile jwt stop token-service` stops the
service.

| User           | Password    | Groups                | In FloorMesh   |
| -------------- | ----------- | --------------------- | -------------- |
| `jwt-editor`   | `floormesh` | `floormesh-editors`   | team Editors   |
| `jwt-operator` | `floormesh` | `floormesh-operators` | team Operators |
| `jwt-viewer`   | `floormesh` | `floormesh-viewers`   | team Viewers   |
| `jwt-admin`    | `floormesh` | `floormesh-admins`    | administrator  |
| `jwt-nobody`   | `floormesh` | none                  | no team        |

```sh
token=$(curl -s localhost:8190/auth/login -H 'content-type: application/json' \
  -d '{"username": "jwt-editor", "password": "floormesh"}' | jq -r .access_token)
curl -s localhost:8000/api/auth/me -H "Authorization: Bearer $token"
```

| Endpoint                     | What it does                                                                |
| ---------------------------- | --------------------------------------------------------------------------- |
| `POST /auth/login`           | `{username, password}` → `access_token`, `refresh_token`, `profile`         |
| `POST /auth/refresh`         | `{refresh_token}` → a new pair; a refresh token used twice ends the session |
| `POST /auth/logout`          | `{refresh_token}`: the session ends                                         |
| `POST /oauth/token`          | The OAuth 2.0 password grant, form-encoded; `invalid_grant` for a wrong password |
| `GET /auth/me`               | The access token's claims                                                   |
| `GET /.well-known/jwks.json` | Its public key                                                              |
| `GET /fleet-api/agvs/{agv}/diagnosis` | A fleet manager's diagnosis of a vehicle: what the demo's AGV probe asks |
| `GET /fleet-api/silent`      | Takes the request and answers a minute later, after any integration's `timeout` |
| `POST /webhooks/{name}`      | A system taking FloorMesh's webhooks (ADR-0042): signed with `TOKEN_SERVICE_WEBHOOK_SECRET` (`dev-webhook-secret`) and recent, else 401; `flaky` answers 503 to each delivery the first time |
| `GET /webhooks/{name}`       | The last 50 requests `name` took: delivery, event, tries, body               |

Access tokens are JWTs signed with Ed25519 (`alg: EdDSA`, ten minutes:
`TOKEN_SERVICE_LIFETIME`). They carry `sub` (the username), `name`, `email`,
`groups`, `iss`, `aud` (`floormesh`), `iat`, `exp` and `jti`. After 5 wrong
passwords for a user, or 20 from one address, within 15 minutes, it answers 429.
The key is new at every start and nothing is kept. Browsers reach the service at
`http://<FLOORMESH_DEV_HOST>:8190`, which is the issuer, and the backend at
`http://token-service:8000` on the stack's network.

It also serves [examples/intranet](../../../examples/intranet) at `/`
(`TOKEN_SERVICE_PAGES`): an intranet page that signs in with these tokens and
embeds FloorMesh's web components ([docs/embedding.md](../../../docs/embedding.md)).
`scripts/dev-jwt.sh` makes FloorMesh trust its origin (`FLOORMESH_ALLOWED_ORIGINS`).

Never run it outside development: its users and their password are public.
