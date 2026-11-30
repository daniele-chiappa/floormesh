# Deploying FloorMesh

FloorMesh runs as one container: the server, with its web client on the same
origin. PostgreSQL and an S3-compatible storage run next to it. MQTT brokers,
fleet managers and the other data sources are usually the site's own.
`deploy/production/` has what a deployment needs:

| File              | What                                                                                 |
| ----------------- | ------------------------------------------------------------------------------------ |
| `Dockerfile`      | The image, built from the repository root                                            |
| `compose.yaml`    | FloorMesh, PostgreSQL, RustFS; optional Caddy (profile `proxy`) and Mosquitto (`mqtt`) |
| `init-secrets.sh` | Random passwords and keys, once, in `./secrets`                                      |
| `.env.example`    | The settings to copy into `.env`                                                     |
| `Caddyfile`       | HTTPS in front of FloorMesh, for profile `proxy`                                     |
| `mosquitto.conf`  | The broker of profile `mqtt`, with passwords                                         |
| `config/`         | The site's files (connectors, shifts, alarms), mounted at `/etc/floormesh`           |

A host with Docker Engine and Compose v2 is all it takes. A small site (a few
hundred entities) runs well on 2 cores and 4 GB of memory. Analyses and builds of maps
run in processes of their own, one at a time, each bounded in time and memory and giving
its memory back when it ends ([ADR-0061](adr/0061-map-jobs-in-processes.md)). A plant's
whole CAD drawing drawn as it is, every layer (a 55 MB DXF, 850,000 primitives), takes
about 3 GB while it builds, beside the backend: keep 6 GB on a server that builds such
drawings, 4 GB where the drawings' sources leave out what is not needed
([maps.md](maps.md)). History takes
the most disk: `floormesh history measure` estimates it for a given site
([history.md](history.md)).

## Install

```sh
cd deploy/production
./init-secrets.sh          # prints the first administrator's password
cp .env.example .env       # set FLOORMESH_PUBLIC_URL and FLOORMESH_DOMAIN
docker compose build       # or set FLOORMESH_IMAGE to an image you pulled
docker compose --profile proxy up -d --wait
```

The server applies the database migrations when it starts, then serves on
`127.0.0.1:8000` behind the proxy. With profile `proxy`, Caddy gets a
certificate for `FLOORMESH_DOMAIN` from Let's Encrypt. The domain must point
at the host, and ports 80 and 443 must reach it. Sign in as `admin` with the
password `init-secrets.sh` printed (`secrets/admin_password`): FloorMesh asks
you to choose your own before anything else. No demo users or data are
created.

`GET /health` says the server answers (the container's health check), and
`GET /ready` says it can work: started, database and storage reachable, the
schema at the expected version (503 otherwise, with the details).

## Secrets

`init-secrets.sh` writes random values into `./secrets` (the directory readable
by its owner only), and keeps any that exist. The files are handed to the
containers as Docker secrets:

| File                | For                                                        |
| ------------------- | ---------------------------------------------------------- |
| `postgres_password` | PostgreSQL, and FloorMesh's database connection            |
| `s3_access_key`     | RustFS, and FloorMesh's storage client                     |
| `s3_secret_key`     |                                                            |
| `secret_key`        | Keyed hashes, such as people's pseudonyms in views; the key of FloorMesh's OPC UA certificate ([opcua.md](opcua.md)) |
| `admin_password`    | The first administrator, created while there are no users   |
| `oidc_providers`    | The identity providers people sign in with: `[]`, none, until you add one (below) |
| `metrics_token`     | What Prometheus sends to read `/metrics` ([operations](operations.md))      |

A connector's secrets are references too
([connectors.md](connectors.md#secrets)): put the MQTT password into
`secrets/mqtt_password`, hand it to the `floormesh` service as one more Docker
secret (in a `compose.override.yaml`), and write
`password: file:/run/secrets/mqtt_password` in the connector's broker settings.

Any FloorMesh setting can be read from a file this way: `FLOORMESH_<NAME>_FILE`
names the file for `FLOORMESH_<NAME>`, and setting both is refused. The
database's password can be given apart from its URL
(`FLOORMESH_DATABASE_PASSWORD` or `_FILE`), so that the URL holds no secret.

## The production profile

The image runs with `FLOORMESH_ENV=production`. The server then refuses to
start, and says why, while:

- `FLOORMESH_PUBLIC_URL` is not set;
- the public URL is plain HTTP while cookies are sent over HTTPS only. On a
  trusted network without TLS, set `FLOORMESH_COOKIE_SECURE=false` on purpose;
- `FLOORMESH_SECRET_KEY` is missing or shorter than 16 characters;
- a secret is one of the development stack's (`floormesh`, `floormesh-dev-only`,
  and the like);
- the demo is on (`FLOORMESH_DEMO_SEED`, `FLOORMESH_DEMO_SITE_DIR`);
- the first administrator would be created with the default password.

In production GraphiQL is off unless `FLOORMESH_GRAPHQL_IDE=true`: its page
loads scripts from elsewhere. Every response carries
`X-Content-Type-Options: nosniff` and `Referrer-Policy: same-origin`. Behind
HTTPS, it also carries `Strict-Transport-Security`. The web client's pages
carry a Content-Security-Policy:

- scripts come from the server only, with nothing inline and no `eval`: the
  documents' validators are compiled at build time;
- styles come from the server, and inline;
- images, fonts and data come from the server, `data:` and `blob:`.

Other sites may not frame the client, except its share links:
`FLOORMESH_EMBED_ORIGINS` lists the origins that may (`*` by default, since a
link is read-only and its token is its secret).

## Settings

Every `FLOORMESH_*` variable of `.env` reaches the server. The ones a site
usually sets:

| Variable                                   | Meaning                                                                    |
| ------------------------------------------ | -------------------------------------------------------------------------- |
| `FLOORMESH_PUBLIC_URL`                     | Where people open FloorMesh (the proxy's address)                          |
| `FLOORMESH_DOMAIN`, `FLOORMESH_TLS`        | Profile `proxy`: the certificate's domain; `tls internal` without public DNS |
| `FLOORMESH_IMAGE`                          | The image to run (default `floormesh:latest`, built by `compose build`; a release's: `ghcr.io/daniele-chiappa/floormesh:<version>`) |
| `FLOORMESH_BIND`, `FLOORMESH_PORT`         | Where the server listens on the host (default `127.0.0.1:8000`)            |
| `FLOORMESH_CONNECTORS_FILE`                | `/etc/floormesh/connectors.yaml`: data sources managed by the file ([connectors.md](connectors.md#the-file-and-the-database)) |
| `FLOORMESH_SHIFTS_FILE`                    | Shifts and planned stops ([shop-floor.md](shop-floor.md))                  |
| `FLOORMESH_ENERGY_FILE`                    | Energy indicators and baselines ([energy.md](energy.md#indicators))        |
| `FLOORMESH_ALARMS_FILE`                    | Notification channels, escalation and sirens ([alarms.md](alarms.md))      |
| `FLOORMESH_ATTENDANCE_MAX_PRESENCE`        | How long a clock-in counts with no clock-out (default `16h`, [shop-floor.md](shop-floor.md)) |
| `FLOORMESH_HISTORY_*_RETENTION`            | How long history is kept ([history.md](history.md))                        |
| `FLOORMESH_BOOTSTRAP_ADMIN_USERNAME`       | The first administrator's name (default `admin`)                           |
| `FLOORMESH_MAX_UPLOAD_MB`                  | The largest map file accepted (default 100)                                |
| `FLOORMESH_BUILD_WORKERS`                  | Map analyses and builds at once, each in a process of its own (default 1; [ADR-0061](adr/0061-map-jobs-in-processes.md)) |
| `FLOORMESH_BUILD_TIMEOUT`                  | How long one may take before it is stopped (default `10m`)                 |
| `FLOORMESH_BUILD_MEMORY_MB`                | The memory one may take (default 4096; 0: no limit)                        |
| `FLOORMESH_TRUSTED_PROXIES`                | Whose `X-Forwarded-*` headers are believed (default `*`, see below)        |
| `FLOORMESH_EMBED_ORIGINS`                  | Origins whose pages may frame share links (default `*`)                    |
| `FLOORMESH_ALLOWED_ORIGINS`                | Other origins trusted to embed FloorMesh: their pages may frame it, call the API with the person's session (CORS) and use it on the WebSocket ([embedding.md](embedding.md), [ADR 0035](adr/0035-embedding-in-other-sites.md)); the public URL's always may |
| `FLOORMESH_COOKIE_SECURE`                  | `false` only for plain HTTP on a trusted network                           |
| `FLOORMESH_MCP_ENABLED`                    | `false` to turn off the MCP server at `/mcp`, for agents with an API token ([ADR 0060](adr/0060-an-mcp-server-for-maps.md)) |
| `FLOORMESH_MCP_CALLS_A_MINUTE`             | Tool calls an agent may make in a minute (default 120)                    |
| `FLOORMESH_MCP_RENDER`                     | `false` so that agents get no images of floors: where no plan may reach a model as a picture |
| `FLOORMESH_MCP_PUBLISH`                    | `true` to let agents publish a map's draft (`publish_draft`); off by default: a person publishes it |
| `FLOORMESH_AGENT_URL`                      | The agent service as the backend reaches it (`http://agent:8100`): the map editor's agent is off without it ([agent.md](agent.md)) |
| `FLOORMESH_AGENT_SECRET`                   | Shared with the agent service (required with `FLOORMESH_AGENT_URL`; 16 characters at least in production) |
| `FLOORMESH_AGENT_PUBLISH`                  | `false` so that the agent in a map's editor does not publish; on by default, as the person it acts for may ([ADR-0071](adr/0071-an-agent-in-the-map-editor.md)) |
| `FLOORMESH_AGENT_VIEWS`                    | `false` so that the agent is in map editors only; on by default, it answers in live views as well, reading them as anyone who opens them ([ADR-0072](adr/0072-the-agent-in-a-live-view.md)) |
| `FLOORMESH_AGENT_ACTIONS`                  | `false` so that the agent in a live view only reads; on by default, it proposes actions there, which the backend carries out once the person says yes (ADR-0073) |
| `FLOORMESH_DOCS_DIR`                       | The guides the help pages show, and agents read through `/mcp` (the image's `/opt/floormesh/docs`; unset: no help, [ADR-0075](adr/0075-the-instance-serves-its-guides.md)) |
| `FLOORMESH_WS_COMPRESSION`                 | `false` to send live messages uncompressed: wall screens on the plant's network ([operations](operations.md#capacity)) |
| `FLOORMESH_LOG_FORMAT`, `FLOORMESH_LOG_LEVEL` | `json` (default here) or `console`; `info` ([operations](operations.md#logs)) |

The site's files go in `config/`, which is mounted read-only at
`/etc/floormesh`. Nothing in it but its README goes into git.

## Signing in with your identity provider

People can sign in with the accounts they already have, through an OpenID
Connect identity provider: Keycloak, Entra ID, Authentik, Google Workspace, or
LDAP and Active Directory federated by one of them
([ADR 0030](adr/0030-openid-connect-sign-in.md)).

At the provider, register a client for FloorMesh:

- the Authorization Code flow ("standard flow"), confidential (with a client
  secret), PKCE `S256` allowed or required;
- the redirect URI `{FLOORMESH_PUBLIC_URL}/api/auth/oidc/{name}/callback`, e.g.
  `https://floormesh.example.com/api/auth/oidc/company/callback`, `{name}` being
  the one you give the provider below;
- the scopes `openid`, `profile` and `email`.

Then write the provider into `secrets/oidc_providers` (a JSON list, since it
holds the client secret) and restart the server:

```json
[
  {
    "name": "company",
    "label": "Company account",
    "issuer": "https://sso.example.com/realms/plant",
    "client_id": "floormesh",
    "client_secret": "the secret the provider gave you"
  }
]
```

| Key              | Meaning                                                                        |
| ---------------- | ------------------------------------------------------------------------------ |
| `name`           | In the URLs and the users' identities: lower-case letters, digits and `-`      |
| `label`          | The button on the sign-in page: *Sign in with {label}*                         |
| `issuer`         | As the provider's discovery document writes it; `https` in production          |
| `discovery_url`  | Where the server reads the discovery document, when it reaches the provider by another address than browsers do (the same Docker network); it must still name `issuer`. Default `{issuer}/.well-known/openid-configuration` |
| `client_id`, `client_secret` | The client registered above; no secret for a public client (PKCE only) |
| `scopes`         | Default `["openid", "profile", "email"]`                                       |
| `username_claim` | The claim new users' usernames are made from (default `preferred_username`)   |
| `link_existing`  | `none` (default), `username` or `email`: see below                             |
| `groups_claim`   | The claim listing the person's groups (default `groups`)                      |
| `group_teams`    | Groups → FloorMesh teams, e.g. `{"/plant/logistics": ["Logistics"]}`: see below |
| `admin_groups`   | Groups whose members are administrators, e.g. `["/plant/it"]`                  |

A person's first sign-in creates their user, without a password, named after
the claim (the part before an `@`, made unique: `ada`, `ada-2`); later sign-ins
bring their name and e-mail address up to date.

What they may see is decided by their teams, as for everyone else. With
`group_teams`, the provider's groups decide the teams it names: at every sign-in
the user joins the teams of their groups and leaves the others it names. Teams it
does not name are left to the administrators, so both can be mixed. Create the
teams first (their access and resources are FloorMesh's), then name them;
the server's log says when a name has no team, and so does the *Users and
teams* page, which shows every provider's and issuer's mappings. The provider must put the groups
in the ID token: in Keycloak, a *Group Membership* mapper on the client's
dedicated scope, *Add to ID token* on (with *Full group path*, groups are
`/parent/child`). `admin_groups` does the same for administrators, and never
demotes the last one. Changes take effect at the next sign-in.

A first sign-in never takes over an existing FloorMesh user, not even one with
the same e-mail address, unless the provider is set with `link_existing`:
`username` or `email` (a verified one) then links it to the local user with
that username or address, which is how the users of a running instance move to
the provider. Set it only if people cannot change those at the provider
themselves. Administrators are never linked: they keep their password, which is
also the way in when the provider is down.

With `FLOORMESH_AUTH_LOCAL_SIGN_IN=administrators` in `.env`, only
administrators sign in with a password; everyone else goes through the provider
(the sign-in page tucks the password form away). Keep at least one
administrator with a password: that is the way in when the provider is down. If
it is lost, set a new one on the server:
`docker compose exec floormesh floormesh users password admin`.

## Signing in with your intranet's tokens

When people already sign in to your intranet through a service that gives them
signed access tokens (JSON Web Tokens, verifiable with the public keys it
publishes, usually at `/.well-known/jwks.json`), FloorMesh can take those
tokens as they are ([ADR 0034](adr/0034-external-json-web-tokens.md)). Your
intranet's applications then call FloorMesh's REST and GraphQL APIs as the
person, with `Authorization: Bearer <token>`. Identity providers that issue
JWT access tokens (Keycloak, Entra ID and others) are issuers in the same way.

Write the issuers into `config/jwt-issuers.json` (they hold no secret: only
where the public keys are), set
`FLOORMESH_JWT_ISSUERS_FILE=/etc/floormesh/jwt-issuers.json` in `.env`, and
restart the server:

```json
[
  {
    "name": "intranet",
    "issuer": "https://auth.example.com",
    "audiences": ["floormesh"],
    "jwks_url": "https://auth.example.com/.well-known/jwks.json",
    "group_teams": { "floormesh-logistics": ["Logistics"] },
    "admin_groups": ["floormesh-admins"]
  }
]
```

| Key               | Meaning                                                                         |
| ----------------- | ------------------------------------------------------------------------------- |
| `name`            | In the users' identities: lower-case letters, digits and `-`; not a provider's name |
| `issuer`          | The tokens' `iss`, exactly                                                     |
| `audiences`       | The tokens' `aud` must name one of these                                       |
| `jwks_url`        | Where the server reads the public keys; `https` in production                  |
| `public_key_file` | Instead of `jwks_url`: a PEM public key, a JWK or a JWKS, e.g. `/etc/floormesh/intranet.pem` |
| `algorithms`      | Default `["EdDSA", "Ed25519", "ES256", "RS256"]`; asymmetric ones only         |
| `leeway`          | Seconds of clock difference allowed on `exp`, `nbf` and `iat` (default 60)     |
| `session_grace`   | Seconds a session made from a token outlives it, waiting for a newer one (default 300) |
| `username_claim`  | The claim new users' usernames are made from (default `sub`)                   |
| `name_claim`, `email_claim` | Where the name and the e-mail address are (default `name`, `email`) |
| `email_verified`  | `true` when the issuer vouches for the addresses (a company directory), for `link_existing: email` |
| `link_existing`, `groups_claim`, `group_teams`, `admin_groups` | As for an identity provider (above) |

The first time FloorMesh sees a person's token, it creates their user (or links
it, with `link_existing`) and syncs their teams from the token's groups, as at
an identity provider's sign-in. Groups must be the ones the token lists: with
Active Directory, a service that puts only *direct* groups in its tokens needs
those groups in `group_teams`, not their parents. A token is refused when its
issuer, audience, signature or times are wrong, and the server's log says why
(`bearer token refused`). A user deactivated in FloorMesh is refused whatever
their token says.

Pages that cannot send a bearer, such as FloorMesh views and components embedded
in the intranet, exchange the token for a session:
`POST /api/auth/token-exchange` with `Authorization: Bearer <token>` sets the
session cookie and answers when that session ends (`expires_at`). The session
ends `session_grace` after the token, unless the page exchanges a newer token
before then: the same cookie then lasts longer. When the identity service
stops giving the person tokens, their FloorMesh session ends within minutes.
Each token is exchanged once. The cookie reaches FloorMesh from the intranet's
pages only when both are on the same site (for example `intranet.example.com`
and `floormesh.example.com`).

People can also sign in on FloorMesh's own form with the issuer's accounts,
when the issuer has a login endpoint: give it a `login`. FloorMesh sends it
the username and the password, and checks the access token it gives back like
any of its tokens. FloorMesh's local passwords are tried first, so its
administrators keep their way in.

```json
"login": {
  "url": "https://auth.example.com/auth/login",
  "label": "Intranet"
}
```

| Key              | Meaning                                                                   |
| ---------------- | ------------------------------------------------------------------------- |
| `url`            | The login endpoint; `https` in production, since passwords go through it   |
| `label`          | What the sign-in page calls these accounts: *With your {label} account*   |
| `format`         | `json` (default): a JSON object with the username and the password. `oauth2-password`: the OAuth 2.0 password grant, form-encoded |
| `username_field`, `password_field` | The JSON object's fields (default `username`, `password`) |
| `token_field`    | The answer's field holding the access token (default `access_token`)      |
| `client_id`, `client_secret` | FloorMesh as a client of the token endpoint, with `oauth2-password`, if it asks |
| `scope`          | The scope asked for, with `oauth2-password`                               |
| `max_age`        | Seconds such a session lasts at most (default 43200, 12 hours)            |

FloorMesh keeps no refresh token: the person's groups and profile are those of
the sign-in, and the session ends after `max_age`. When the issuer answers 429
(too many attempts), the sign-in page says so without counting a failure here.
When the issuer cannot be reached, the page says to try later, and a wrong
password is not assumed. With
`FLOORMESH_AUTH_LOCAL_SIGN_IN=administrators`, local passwords are for
administrators and everyone else signs in with the issuer's accounts.

Signing out of FloorMesh ends its session, not the provider's.

## Behind a proxy of your own

Leave profile `proxy` out, and point your proxy (nginx, Traefik, Nginx Proxy
Manager) at `127.0.0.1:8000`, or wherever `FLOORMESH_BIND` and `FLOORMESH_PORT`
put it. The proxy must:

- pass `Host`, `X-Forwarded-For` and `X-Forwarded-Proto`;
- forward WebSockets on `/ws` (`Upgrade` and `Connection` headers). The server
  pings each connection every 20 s, so idle timeouts of a minute or more are
  enough;
- accept request bodies as large as `FLOORMESH_MAX_UPLOAD_MB`.

A body FloorMesh refuses before reading it (a file too large, an upload without
a session) is read to its end all the same, up to twice `FLOORMESH_MAX_UPLOAD_MB`
and for 10 s at most: a proxy that streams bodies (Traefik, nginx with
`proxy_request_buffering off`) gets the answer instead of a reset connection.

With nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;  # map $http_upgrade in http {}
    client_max_body_size 50m;
}
```

In Nginx Proxy Manager, enable "Websockets Support".

`FLOORMESH_TRUSTED_PROXIES` defaults to `*`, because only the proxy reaches the
server: its port is bound to localhost, or not published at all. Sign-in
throttling and the WebSocket's limits go by the forwarded client address. If the
server's port is reachable from elsewhere, set the variable to the proxy's
address.

## MQTT

Most sites have a broker. Profile `mqtt` starts one for those without, with
accounts and passwords:

```sh
docker compose run --rm mqtt mosquitto_passwd -c /mosquitto/config/accounts/passwords floormesh
docker compose --profile proxy --profile mqtt up -d
```

It listens on `127.0.0.1:1883` (`FLOORMESH_MQTT_BIND`, `FLOORMESH_MQTT_PORT`).
Add TLS to `mosquitto.conf` before devices reach it over networks you do not
trust. Connectors reach it as `mqtt:1883`.

## Updates

```sh
git pull && docker compose build   # or pull the new FLOORMESH_IMAGE
docker compose --profile proxy up -d --wait
```

Run `./init-secrets.sh` again after an update: it keeps the files there are and
makes those a new version needs. The new server applies the migrations as it
starts. `/ready` answers once it
has. Take a backup first: the migrations are tested against the previous
release's data, but a backup is what brings an instance back. `CHANGELOG.md`
says what each release changes, and `floormesh --version` (or `/health`) which
one runs.

## Backups

`floormesh backup create` writes the whole instance into one archive:
PostgreSQL's tables (maps and their versions, views, widgets, users, rules,
history) and the files of the S3 storage (maps' sources, widgets' files, built
scenes). It takes a consistent picture of the database while the server runs.
With `-` it writes to stdout:

```sh
docker compose exec -T floormesh floormesh backup create - > floormesh-$(date +%F).tgz
```

To restore one, into a database without FloorMesh's tables (a new host, or
after `docker compose down -v`), start the database and the storage, restore,
then start FloorMesh:

```sh
docker compose up -d --wait postgres storage
docker compose run --rm -T --no-deps floormesh floormesh backup restore - < floormesh-2026-09-29.tgz
docker compose --profile proxy up -d --wait
```

Restore into an instance that holds something with `--replace`, which drops
its tables and empties its storage first. Stop the server while restoring. A
backup made by an earlier version comes back migrated to the current one. A
backup of a newer version is refused.

A backup holds password hashes and every other secret the database keeps. It
leaves the sessions out, so everyone signs in again after a restore. Keep
backups as safe as the database, and keep `secrets/` apart: the restored
instance needs the same secret key for pseudonyms to stay the same.
