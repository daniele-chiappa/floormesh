# 0031. API tokens: a service account each, with the access a team would give

- **Status:** accepted
- **Date:** 2026-09-29

## Context

Machines use FloorMesh too: an MES that reads where the AGVs are, a script that
acknowledges alarms from a ticketing system, a display that should see more than a
share link shows (people unanonymized for the safety office, say). They cannot sign
in through a form or an identity provider, and a person's password in a script is a
password that leaks and that nobody dares to change.

What has to hold:

- A token reads, or does, **only what it was given**: a token for one view reaches
  that view through REST, GraphQL and the WebSocket, and nothing else.
- Only its hash is stored; it expires if asked to; it is revoked at once and for good;
  what it does is audited under a name.
- It fits the rest: everything that records who did something (the audit log, alarm
  acknowledgements, moves, collaborators) points at a user.

## Decision

- A token is `fmt_` and 43 random characters (`secrets.token_urlsafe(32)`), sent as
  `Authorization: Bearer fmt_…`. It is shown once, when it is made; the server keeps
  its SHA-256 and its first 12 characters to tell tokens apart. The prefix tells it
  from a session token, and secret scanners what it is.
- Each token has **its own service account**: a user with `is_service`, made with the
  token (`token-<name>`), that has no password, never signs in, cannot be made an
  administrator nor put in a team, is never linked to an identity provider's user, and
  is **not a member of the workspace**. It is what the audit log and every other
  record of who did something name. Revoking the token deactivates it.
- What the bearer may do is the token's own **grant, shaped like a team's**: `read` or
  `write` (not `admin`: managing resources stays with people), on every map and view or
  on selected ones, and permissions (`persons:full`, `alarms:ack`, …). The principal
  is the service account with that one grant, nothing else: not being a workspace
  member, it does not see what is shared with the workspace. Resources are checked to
  exist when the token is made.
- `AuthService.principal` takes a session token or an API token alike, so REST (the
  same dependencies), GraphQL (its context) and the WebSocket (the handshake's
  `Authorization` header; the live hub re-checks subscriptions with the same call)
  need no other change. A request with a bearer token needs no `X-FloorMesh-Request`
  header: it is no ambient credential a page elsewhere could make a browser send.
- Tokens are made and revoked by instance administrators (`/api/tokens`, the
  **Tokens** page), with a name, the grant and an expiry (30 days, 90, a year, or
  until revoked). `last_used_at` is written at most once a minute.

## Alternatives considered

- **Personal access tokens** (acting as the person who made them, Gitea-style):
  a script then does everything its author may, and stops working when they leave.
  A machine gets an identity of its own instead.
- **A service account with several tokens, its access from teams**: closer to
  Gitea's bot users, but FloorMesh has no page for teams yet, and "one token, one
  grant, one name in the audit log" is simpler to reason about. Rotating a token is
  making a new one and revoking the old.
- **A principal with no user behind it**: about twenty foreign keys point at `users`;
  each would need a second kind of actor.
- **Signed tokens (JWT)** instead of looked-up ones: they cannot be revoked at once
  without a list of revoked ones, which is a lookup anyway.
- **Tokens in the WebSocket's URL or subprotocol** for browsers: a URL ends up in
  logs, and no FloorMesh page uses a token yet. Clients that are not browsers send
  the header; the handshake is the place to add a subprotocol if a display client
  needs one.

## Consequences

- A token's secret is as good as a password until it is revoked: the page says so,
  and shows it once.
- Revoking a token ends its REST, GraphQL and live use at once; an expired one is
  refused at once and its live subscriptions end at the next periodic check.
- The users list shows service accounts (`is_service`), deactivated with their token.
