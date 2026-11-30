# Keycloak for development

The `sso` profile of the development stack runs [Keycloak](https://www.keycloak.org)
with the realm `floormesh-demo` of this folder, so that signing in through an
identity provider ([ADR-0030](../../../docs/adr/0030-openid-connect-sign-in.md))
can be tried and tested. From the repository root:

```sh
scripts/dev-sso.sh                                    # browsers at http://localhost:5173
FLOORMESH_DEV_HOST=192.168.1.20 scripts/dev-sso.sh    # browsers reach the host at this address
```

It starts Keycloak on port 8180 (`FLOORMESH_KEYCLOAK_PORT`) and starts the backend
again with Keycloak as its identity provider: the sign-in page gets *Sign in with
Keycloak (development)*. When the token service runs (`scripts/dev-jwt.sh`), the
backend keeps trusting its tokens too. `docker compose up -d backend` goes back to passwords
only; `docker compose --profile sso stop keycloak` stops Keycloak.

| User           | Password    | Groups                             | In FloorMesh          |
| -------------- | ----------- | ---------------------------------- | --------------------- |
| `sso-editor`   | `floormesh` | `/plant/editors`                   | team Editors          |
| `sso-operator` | `floormesh` | `/plant/operators`                 | team Operators        |
| `sso-viewer`   | `floormesh` | `/plant/viewers`                   | team Viewers          |
| `sso-admin`    | `floormesh` | `/floormesh-admins`, `/plant/viewers` | administrator, Viewers |

The groups decide the teams at every sign-in: take a user out of a group in
Keycloak's console (http://localhost:8180, `admin` / `admin`, realm
`floormesh-demo`) and they leave the team the next time they sign in.

Each user has a fixed `id` in the realm, which is the `sub` of their tokens: FloorMesh
knows a person by their provider and `sub`, and a new container, importing the realm again,
gives them the same. A development database whose users signed in before the ids were
fixed has them linked to other `sub`s; link them once to the realm's, rather than have
FloorMesh make `sso-editor-2` and the like:

```sh
docker compose exec -T postgres psql -U floormesh -d floormesh <<'SQL'
UPDATE user_identities i SET subject = v.sub
  FROM users u, (VALUES ('sso-editor', '15600874-cc68-49d7-954a-8cee79ccfe4c'),
                        ('sso-operator', '6e64c16e-961d-4843-bd00-a0a773266263'),
                        ('sso-viewer', 'b7df5b8a-a45c-4b46-a1d7-2665d7c6710c'),
                        ('sso-admin', '368686f0-2608-44d3-ad2a-2b2099a0df0d')) AS v(name, sub)
 WHERE i.user_id = u.id AND u.username = v.name AND i.provider = 'keycloak';
SQL
```

Browsers reach Keycloak at `http://<FLOORMESH_DEV_HOST>:8180`, which is the issuer;
the backend reaches it at `http://keycloak:8080` on the stack's network
(`discovery_url`), where Keycloak lists its token endpoint and keys
(`KC_HOSTNAME_BACKCHANNEL_DYNAMIC`). Nothing here is fit for anything but
development: the passwords are known, the client accepts any redirect URI, and
Keycloak keeps its data in the container (a new container imports the realm again).
