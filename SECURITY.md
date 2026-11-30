# Security Policy

## Supported versions

FloorMesh is still 0.x. Security fixes land on `main` and ship in the next
release; only the latest release is supported.

## Reporting a vulnerability

Please report vulnerabilities **privately** through GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
("Report a vulnerability" under the repository's *Security* tab). Do not open a
public issue, pull request or discussion. The same form takes reports under the
[Code of Conduct](CODE_OF_CONDUCT.md#enforcement).

Include what you can of: affected component and version or commit, steps to
reproduce, impact, and any suggested fix. We aim to acknowledge reports within
five working days and to agree on a disclosure timeline with you.

## Default credentials

On its first start, when the database has no users, FloorMesh creates the
administrator **`admin` with the password `segreta`** and logs a warning while
that password is in use. Change it right after installing (`floormesh users
password admin`), or set `FLOORMESH_BOOTSTRAP_ADMIN_PASSWORD` before the first
start. The development compose also creates the demo users `editor` and
`viewer` with the same password: never enable `FLOORMESH_DEMO_SEED` in
production.

A password someone else chose must be changed before anything else: in
production the first administrator's (written by `init-secrets.sh`), and any
password an administrator resets for another user
(`floormesh users password --must-change` from the console). Until then the
server takes that session for the account page only.

The production image runs with `FLOORMESH_ENV=production`, which refuses to
start with the default administrator's password, the development stack's
secrets, the demo, a missing `FLOORMESH_SECRET_KEY` or `FLOORMESH_PUBLIC_URL`,
or a plain-HTTP public URL with secure cookies on ([deploy.md](docs/deploy.md#the-production-profile)).

## Security model

These properties are design requirements. A way to break any of them is a
vulnerability:

- **The server is the only security boundary.** View filters, permissions and
  privacy rules are enforced by the backend on every REST, GraphQL and
  WebSocket response. The web client only hides or shows UI.
- **Views never leak.** A subscriber, including an anonymous share-link viewer,
  must never receive entities, attributes or history outside the view it is
  entitled to.
- **Access follows the access-control rules** ([ADR-0007](docs/adr/0007-access-control.md)):
  instance administrators, teams, collaborators and visibility. Anonymous
  visitors reach a view only through a share link.
- **Sessions are server-side and revocable.** Only a hash of the session token
  is stored; state-changing requests need the `X-FloorMesh-Request` header;
  repeated failed sign-ins are throttled. Signing out, a deactivation, a
  revoked token or a changed team ends or updates the live views concerned at
  once.
- **A sign-in through an identity provider cannot be forged**
  ([ADR-0030](docs/adr/0030-openid-connect-sign-in.md)): the code flow with
  PKCE; a state used once and bound to the browser that started the sign-in;
  an ID token signed by the provider's published keys with an asymmetric
  algorithm, for this client, this sign-in's nonce, and not expired. A new
  identity never takes over an existing user unless the provider is set to link
  them, and then never an administrator. After signing in, the browser goes to
  a path of this site only. The provider's groups change only the teams its
  configuration names, and never demote the last administrator.
- **An API token reaches only what it was given**
  ([ADR-0031](docs/adr/0031-api-tokens.md)): its service account is no workspace
  member, never signs in and cannot be made an administrator; only the token's
  hash is stored; a revoked or expired token is refused.
- **Connector secrets stay on the server**
  ([ADR-0032](docs/adr/0032-connector-instances-in-the-database.md)): a
  connector's secret fields hold references (`env:NAME`, `file:/path`), never
  values, so no password reaches the database, the API, the web client or the
  logs; a literal is refused.
- **Share links are unguessable and revocable.** Tokens are random, stored
  hashed, and revoking a link closes its open connections.
- **People are protected by default.** Person tracking is hidden, anonymized
  or aggregated unless a user holds the explicit `persons:full` permission.
- **Configuration never executes code.** Mapping rules, layer rules, widget
  conditions and view filters are declarative and validated. Expressions use a
  dedicated parser, never `eval`. Templates are sanitized before rendering.
