# 0034. External JSON Web Tokens: bearers, sessions and delegated sign-in

- **Status:** accepted
- **Date:** 2026-10-02

## Context

In an intranet, people often already sign in somewhere else. A company service
checks their password against the directory (Active Directory, LDAP) and gives
back a short-lived **access token**: a JSON Web Token signed with the service's
private key. The token names the person (`sub`, `name`, `email`) and their groups.
The service publishes its public keys as a JWKS
(`/.well-known/jwks.json`), so any application checks a token on its own, without
calling the service on every request. Identity providers that speak OAuth 2.0 or
OpenID Connect issue access tokens the same way.

FloorMesh signs people in with passwords, with OpenID Connect
([ADR-0030](0030-openid-connect-sign-in.md)), and machines with API tokens
([ADR-0031](0031-api-tokens.md)). None of these takes the tokens the intranet
already has:

- the intranet's own applications want to call FloorMesh's API as the person who
  is using them, with the token they hold;
- FloorMesh's views and components are embedded in the intranet's pages, which
  hold that token, not a FloorMesh session;
- not every such service speaks OpenID Connect: there may be no authorization
  endpoint to redirect to, only `POST /auth/login` with a username and a
  password.

What has to hold:

- **Only tokens that FloorMesh was told to trust.** The issuer and the audience
  are exact, the algorithms are the asymmetric ones of a list (never `none`,
  never HMAC with a public key), and the token has an expiry.
- The same people, teams and administrators as with OpenID Connect: a token's
  groups decide the teams that the configuration maps them to.
- Revocation upstream shows within minutes. Access tokens live for minutes, and
  FloorMesh must not stretch that into days.

## Decision

- **Issuers** are configured like OpenID Connect providers, as a JSON list
  (`FLOORMESH_JWT_ISSUERS`, better from `_FILE`). Each one has:
  - `name`, which is used in its users' identities, like a provider's;
  - `issuer`, the exact `iss`, and `audiences`, at least one of which the `aud`
    must contain;
  - its keys, either `jwks_url` (a JWKS read once and kept, and read again at
    most once a minute for a `kid` it lacks) or `public_key_file` (a PEM or JWK);
  - `algorithms`, a subset of the asymmetric ones (default `EdDSA`, `ES256`,
    `RS256`), and `leeway`, the clock difference allowed on `exp`, `nbf` and
    `iat` (60 s);
  - the claims that hold the person: `username_claim` (default `sub`),
    `name_claim`, `email_claim` and `groups_claim`;
  - `group_teams`, `admin_groups` and `link_existing`, which work as for OpenID
    Connect. The e-mail address links only when the issuer is said to check it
    (`email_verified: true`), since an access token rarely says so itself.

  `exp` and `sub` are required. A token is routed to its issuer by its unchecked
  `iss`, then checked with that issuer's keys alone.
- **One verifier, three uses**:
  1. **Bearer** (this ADR's first step). `Authorization: Bearer <jwt>` on REST,
     GraphQL and the WebSocket, next to API tokens.
     - `AuthService.principal` tells the three credentials apart by their shape:
       `fmt_…` for an API token, three base64url parts for a JWT, anything else
       for a session.
     - A JWT counts only from the `Authorization` header. A cookie that looks
       like one is never a session, so a sibling sub-domain cannot plant one.
     - The first time FloorMesh sees a token, it finds or creates the user and
       syncs the teams and the administrator flag, as at an OpenID Connect
       sign-in. It then keeps the token's user until the token's `exp`, so later
       requests with the same token only check the signature. Requests are not
       CSRF-checked, since a bearer is no ambient credential.
  2. **Exchange**. `POST /api/auth/token-exchange` with the bearer creates a
     FloorMesh session whose cookie embedded pages and components then use.
     - Each `jti` is exchanged once, until its `exp`.
     - The session is **bound to the token**: it ends at the token's `exp` plus a
       grace period (5 minutes by default), unless a newer token of the same
       person renews it. The live views' periodic check then closes its
       WebSockets.
  3. **Delegated sign-in**. FloorMesh's own sign-in form sends the username and
     password to a configured endpoint, then checks the access token it gets back
     like any other.
     - The endpoint takes either JSON `{username, password}` or the OAuth 2.0
       password grant (RFC 6749 §4.3).
     - The session lasts at most the service's own (12 hours by default).
     - FloorMesh keeps no refresh token: the groups and the profile are those
       of the sign-in.
- Users made from tokens are ordinary FloorMesh users with an identity
  (`user_identities`, provider = the issuer's `name`). An issuer's name may not
  be a provider's name, nor `local`.

## Alternatives considered

- **An OpenID Connect provider in front of the company service** (Keycloak with
  LDAP federation). It needs no code, and it remains possible, since ADR-0030
  stands. But it is one more system to run, and it does not help the
  applications that already hold a token.
- **Token introspection (RFC 7662)** for every request. It suits opaque tokens,
  but it calls the service on every request, which signed tokens exist to avoid.
  It can come later as another kind of issuer, behind the same verifier.
- **Long FloorMesh sessions from an exchange**, as at a password sign-in. Then
  revocation upstream would not show for hours. Binding the session to the token
  costs one exchange every few minutes, which the page holding the token makes
  anyway.
- **A token in the WebSocket's query string or in a first message.** The URL
  ends up in logs (ADR-0031). On the same site, the exchange's cookie suffices.
  A first `auth` message may come for embedding across sites.
- **Syncing teams on every request.** That means writes on every request. Doing
  it once per token keeps groups at most one token's lifetime late, a few
  minutes.

## Consequences

- An intranet's applications call FloorMesh as the person, and its pages embed
  FloorMesh with the token they already have. Its identity service stays the one
  place that knows passwords, except for the delegated sign-in, which passes the
  password through without keeping it.
- A deactivated FloorMesh user is refused, whatever the token says. A person
  removed from the directory keeps FloorMesh access only until the token
  expires: minutes for bearers and bound sessions, the session's age for a
  delegated sign-in.
- The issuer's keys are trusted: a stolen signing key signs anyone in. The
  production checks warn about an issuer not reached over HTTPS.
- Every token FloorMesh has seen has its user kept in memory until `exp`. The
  number kept is bounded, and the oldest are dropped past the limit.
