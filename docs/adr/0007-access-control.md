# 0007. Access control modelled on Gitea; server-side sessions

- **Status:** accepted
- **Date:** 2026-09-26

## Context

FloorMesh needs to say who can see and change which maps and views, with
enough flexibility for plants organised in departments (logistics, safety,
maintenance). Users should also be able to sign in with a username, which is
what directory services such as LDAP usually provide, or with an e-mail
address.

The original plan had fixed workspace roles (`admin`, `editor`, `viewer`) plus
per-resource grants. Gitea's model, which many administrators already know,
has proven flexible: organizations, teams with an access level on all or
selected repositories, per-repository collaborators, and repository
visibility.

## Decision

### Access (Gitea mapped onto FloorMesh)

| Gitea                                   | FloorMesh                                                        |
| --------------------------------------- | ---------------------------------------------------------------- |
| Site administrator                      | User with `is_admin`: users, teams, connectors, settings; `admin` on every map and view |
| Organization                            | Workspace (a single `default` one for now)                       |
| Team: access, all or selected repos, "can create" | Team: `read`, `write` or `admin` on all or selected maps and views, `can_create`, extra `permissions` (`persons:full`) |
| Repository collaborator                 | Collaborator on one map or view; the creator gets `admin`        |
| Repository visibility                   | Map and view visibility: `private`, `workspace`, `public`        |

A user's access to a resource is the **highest** of: `admin` for instance
administrators, the access of each team covering the resource, the user's own
collaborator access, and `read` when the visibility is `workspace` or `public`
(for workspace members). Levels are ordered `none < read < write < admin`:

| Action                                    | Needs   |
| ----------------------------------------- | ------- |
| See a map or a view                       | `read`  |
| Edit a map (drafts, sources, rules) or publish it; edit a view | `write` |
| Manage visibility, collaborators, deletion; create share links | `admin` |

Two deliberate differences from Gitea:

- **`public` never means anonymous.** Anonymous visitors reach a view only
  through a share link token. `public` marks resources readable by every
  signed-in user and allowed to have share links.
- **`persons:full` is never implicit**, not even for administrators. Seeing
  people unanonymized is always an explicit team permission on the resources
  concerned (privacy by design).

The spec's example users map onto this: `admin` is an instance administrator,
`editor` is in the team *Editors* (`write` on everything, `can_create`), and
`viewer` is in the team *Viewers* (`read` on everything).

The policy lives in `floormesh.auth.access` as pure functions over a
`Principal` (the user with their teams and collaborations), so it is tested
exhaustively without a database.

### Sign-in

- **Password providers** check an identifier and a password. The local
  provider (Argon2id hashes) is implemented. An LDAP provider can be added with
  the same interface. A **redirect provider** interface is reserved for OpenID
  Connect.
- `FLOORMESH_AUTH_LOGIN_FIELD` selects the identifier: `username` (default) or
  `email`. Usernames are lower-cased and required; e-mail addresses are
  optional.
- **Sessions are opaque and server-side**: a random token in an `HttpOnly`,
  `SameSite=Lax` cookie (`Secure` outside development). Only its SHA-256 is
  stored. Sessions end after an idle timeout (default 12 h) or a maximum age
  (default 7 days). Logout, password changes and deactivation revoke sessions
  immediately. `POST /api/auth/refresh` rotates the token.
- **CSRF**: every state-changing request must carry the
  `X-FloorMesh-Request` header, which a cross-site page cannot send without a
  CORS preflight that the API never grants.
- **Brute force**: failed sign-ins are counted per account and per client
  address; after 10 failures in 15 minutes that key is refused for the rest of
  the window. Unknown accounts cost the same time to check as known ones.
- **First start**: when the database has no users, the administrator `admin`
  with the password `segreta` is created (configurable), and a warning is
  logged while the default password is in use.

## Alternatives considered

- **Fixed workspace roles only** (the original plan). Simpler, but "logistics
  sees these three views" needs per-user grants on every resource.
- **JWT access tokens with refresh tokens.** Stateless, but revocation needs a
  denylist, and a stolen token lives until it expires. With a single backend
  process, a session lookup per request costs almost nothing.
- **Double-submit CSRF tokens.** Equivalent protection, more moving parts than
  a required custom header.

## Consequences

- Every endpoint that touches a map or a view resolves the principal and calls
  `can()`. The WebSocket and share-link checks (steps 9 and 11) reuse the same
  policy.
- A fresh installation opens with well-known credentials. The warning,
  `SECURITY.md` and `deploy/.env.example` say to change them. Forcing a change
  on first sign-in is a candidate follow-up.
- Login throttling is in memory, like the rest of the live state (single
  process, ADR-0005).
