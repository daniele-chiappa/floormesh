# 0030. Signing in through an identity provider with OpenID Connect

- **Status:** accepted
- **Date:** 2026-09-29

## Context

A plant already has its people in a directory (Active Directory, LDAP), often behind
an identity provider (Keycloak, Entra ID, Authentik, Google Workspace). Keeping a
second list of users and passwords in FloorMesh is what makes administrators say no.
[ADR 0007](0007-access-control.md) kept a place for a *redirect provider*; this ADR
fills it.

What has to hold:

- People sign in with the identity provider's own page; FloorMesh never sees their
  password.
- A user is created the first time they sign in, so an administrator does not have
  to create every account by hand.
- The sign-in cannot be forged: not by replaying a callback, not by making someone
  else's browser finish a sign-in the attacker started (login CSRF), not with a token
  the provider did not sign for this client.
- It works in a single process with no extra service (the production profile runs one
  process, [deploy](../deploy.md)).

## Decision

### Protocol

OpenID Connect, **Authorization Code flow with PKCE** (`S256`), a confidential client
(a client secret) or a public one (PKCE only):

1. `GET /api/auth/oidc/{provider}/start?next=/views/logistics` makes a `state`, a
   `nonce` and a PKCE verifier, keeps them **in the server's memory** for 10 minutes
   (at most 10,000 sign-ins in progress; the oldest go first), puts the `state` in a
   short-lived `HttpOnly`, `SameSite=Lax` cookie scoped to `/api/auth/oidc/`, and
   redirects to the provider's authorization endpoint.
2. The provider sends the browser back to `/api/auth/oidc/{provider}/callback` with
   a `code` and the `state`. The state must be one in progress, not expired, **match
   the cookie** (so only the browser that started the sign-in finishes it) and be
   used once.
3. The server exchanges the code at the token endpoint with the verifier (and the
   client secret, `client_secret_basic` or `client_secret_post` as the provider
   advertises) and validates the **ID token**: signed by a key of the provider's
   JWKS with an asymmetric algorithm the provider advertises (never `none`, never
   HMAC); `iss` the configured issuer; `aud` containing the client id (and `azp` the
   client id when there are several audiences); `exp`, `iat` with a minute of leeway;
   `nonce` the one sent.
4. The user is found or created (below), a FloorMesh session starts exactly as after
   a password sign-in, and the browser goes to `next`: a path of this site only
   (`/…`, not `//…`), anything else goes to `/`.

Discovery (`{issuer}/.well-known/openid-configuration`) is read the first time a
provider is used and kept; its `issuer` must be the configured one. The JWKS is kept
too, and read again (at most once a minute) when a token names a key it does not
have, which is how providers roll their keys. The access token is not used: what
FloorMesh needs is in the ID token.

A failed sign-in goes back to the sign-in page with a code (`?sso_error=failed`,
`cancelled`, `inactive`, `unavailable`); what went wrong is in the server's log, not
in the URL.

### Users

An identity is the provider's name and the token's `sub`, stored in
`user_identities (provider, subject) → user`. The first sign-in of an identity:

- **creates a user** with no password: the username from `preferred_username` (the
  claim is configurable), falling back on the e-mail address and then `sub`, made to
  fit FloorMesh's usernames (the part before an `@`, other characters as `-`) and
  unique (`ada`, `ada-2`, …); the display name from `name`; the e-mail address when
  no other user has it. Every sign-in updates the display name and the e-mail address
  the same way: the provider is where they are kept.
- **does not link to an existing user** by default, not even one with the same
  e-mail address: at a provider where people edit their own e-mail address or
  username, that would hand over someone else's account. A provider set with
  `link_existing: "username"` or `"email"` (a verified one, `email_verified`) links
  a first sign-in to the local user with that username or address, for moving the
  users of a running instance to the provider. It **never links to an
  administrator**, who keeps signing in with a password.

A deactivated user is refused as with a password. An administrator can still give a
provider's user a password (a reset); they then may sign in both ways.

### Groups, administrators, and the way in when the provider is down

What people may do is decided by their teams, as for every user. A provider can
decide some of them, as Gitea's OAuth2 sources do:

- `group_teams` maps the provider's groups (the `groups_claim` of the ID token,
  `groups` by default: Keycloak's full group paths, Entra ID's object ids) to
  FloorMesh teams **by name**. The teams it names are *synchronized*: at every sign-in
  the user joins those of their groups and leaves the others. Teams it does not name
  stay managed by hand, so a plant can mix both. A team is never created from a
  group: its access, resources and permissions are an administrator's decision; a
  name with no team is logged at start and at sign-in. A token without the claim
  counts as no groups (and is logged: usually the provider does not send them).
- `admin_groups` makes the members of those groups instance administrators, and
  takes it away when they leave, but never from the last active administrator.
- Changes take effect at the next sign-in, and reach the user's live views then
  (`view_changed` or `access_ended`). Every change is audited with the provider's
  name.

`FLOORMESH_AUTH_LOCAL_SIGN_IN=administrators` keeps the password form for
administrators only, so that everyone else goes through the provider and a local
password left over from before cannot be used; it needs a provider. The
administrators' passwords are the way in when the provider is down, and
`floormesh users password` on the server's console the way back when those are lost.

### Configuration

`FLOORMESH_OIDC_PROVIDERS`: a JSON list, or `FLOORMESH_OIDC_PROVIDERS_FILE` with the
JSON in a secret file, since it holds client secrets. Each provider has a `name`
(in its URLs, a slug), a `label` (its button: *Sign in with …*), the `issuer`, the
`client_id`, an optional `client_secret`, the `scopes` (`openid profile email`),
the `username_claim` and `link_existing`. The redirect URI to register at the
provider is `{FLOORMESH_PUBLIC_URL}/api/auth/oidc/{name}/callback`; without a public
URL it is worked out from the request. In production an issuer must be `https`.

`GET /api/auth/config` lists the providers (name and label) for the sign-in page,
which shows a button for each next to the password form.

## Alternatives considered

- **authlib's OAuth client**: complete, but it brings a framework integration layer
  and session middleware FloorMesh does not use, and its JOSE part is now joserfc
  anyway. The flow is a few requests; FloorMesh does them with `httpx` and verifies
  the tokens with **joserfc**, which is maintained by the same author and does JWS,
  JWK and the claims checks.
- **Keeping the sign-ins in progress in the database or in a signed cookie**: needed
  with several processes. The production profile runs one process
  ([deploy](../deploy.md)); a restart during a sign-in costs one more click. The store is
  one class, to be replaced if that changes.
- **The implicit flow, or a SPA doing the flow itself**: tokens in the browser, which
  the OAuth security BCP advises against. The server-side code flow ends in the same
  opaque session cookie as a password sign-in, so the rest of FloorMesh (REST,
  GraphQL, WebSocket, the immediate end of sessions) has nothing new to handle.
- **Linking by e-mail address automatically**: the usual account takeover at
  providers where the address is not controlled; opt-in per provider instead.
- **Logging out of the provider too** (RP-initiated logout): signing out of
  FloorMesh ends its session; the provider's session is the provider's. It can be
  added with `end_session_endpoint` if plants ask for it.

## Consequences

- The provider must be reachable from the server (token endpoint, JWKS) and from the
  browsers (authorization endpoint) at the same issuer URL.
- Users created by a provider have no password: the account page says where they sign
  in instead of offering a password change.
- A group renamed at the provider silently stops granting its teams until
  `group_teams` follows: the log says which teams a sign-in could not find, not which
  groups it did not know (most of a person's groups are nothing to FloorMesh).
- LDAP stays out of FloorMesh: plants federate it in their identity provider.
- A test double of an identity provider (`httpx.MockTransport`) exercises the whole
  flow, including every refusal, without a real provider; the Keycloak development
  profile comes with the demo step of this iteration.
