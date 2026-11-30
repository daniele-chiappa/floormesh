"""Signing in through an identity provider with OpenID Connect (ADR 0030)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import Response
from joserfc.jwk import RSAKey
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from structlog.testing import capture_logs

from floormesh.api.auth import SIGN_IN_COOKIE, local_path
from floormesh.auth import oidc
from floormesh.settings import OidcProviderSettings
from tests.api.conftest import Api, AppFactory
from tests.auth.fake_idp import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeIdentityProvider

START = "/api/auth/oidc/plant/start"
CALLBACK = "/api/auth/oidc/plant/callback"


@pytest.fixture
def idp(monkeypatch: pytest.MonkeyPatch) -> FakeIdentityProvider:
    provider = FakeIdentityProvider()
    monkeypatch.setattr(oidc, "http_client", provider.client)
    return provider


@pytest.fixture
def signing_in(running_app: AppFactory, idp: FakeIdentityProvider) -> Any:
    """The app with the provider `plant` configured (`**provider` changes its settings)."""

    @asynccontextmanager
    async def start(settings: dict[str, Any] | None = None, **provider: Any) -> AsyncIterator[Api]:
        config = {"name": "plant", "label": "Plant account", "issuer": ISSUER,
                  "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET} | provider  # fmt: skip
        async with running_app(
            oidc_providers=(OidcProviderSettings(**config),), **(settings or {})
        ) as api:
            yield api

    return start


async def sign_in(
    api: Api, idp: FakeIdentityProvider, next_path: str | None = None, **claims: Any
) -> Response:
    """Start, sign in at the provider, come back: the callback's response."""
    started = await api.get(START, params={"next": next_path} if next_path else None)
    assert started.status_code == 302, started.text
    code, state = idp.authorize(started.headers["location"], **claims)
    return await api.get(CALLBACK, params={"code": code, "state": state})


async def refused_because(api: Api, idp: FakeIdentityProvider) -> str:
    """Sign in, expecting a refusal: why, as the server's log says."""
    with capture_logs() as logs:
        assert failure(await sign_in(api, idp)) == "failed"
    assert (await api.get("/api/auth/me")).status_code == 401
    [refusal] = [entry for entry in logs if entry["event"] == "sign-in refused"]
    return str(refusal["reason"])


def failure(response: Response) -> str | None:
    """The code the sign-in page is sent back with, if any."""
    assert response.status_code == 302
    location = urlsplit(response.headers["location"])
    if location.path != "/login":
        return None
    return parse_qs(location.query)["sso_error"][0]


async def test_the_first_sign_in_creates_the_user_the_next_ones_find_them(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    async with signing_in() as api:
        config = (await api.get("/api/auth/config")).json()
        assert config["identity_providers"] == [{"name": "plant", "label": "Plant account"}]
        assert config["providers"] == ["local"]

        back = await sign_in(api, idp, "/views/logistics-agv")
        assert (back.status_code, back.headers["location"]) == (302, "/views/logistics-agv")
        assert SIGN_IN_COOKIE in back.headers["set-cookie"]  # cleared
        me = (await api.get("/api/auth/me")).json()
        assert (me["username"], me["display_name"], me["email"]) == (
            "ada", "Ada Lovelace", "ada@example.com",
        )  # fmt: skip
        assert (me["has_password"], me["is_admin"], me["teams"]) == (False, False, [])
        assert (await api.get("/api/views")).status_code == 200

        await api.logout()
        again = await sign_in(api, idp, name="Ada King")  # renamed at the provider
        assert again.headers["location"] == "/"
        me = (await api.get("/api/auth/me")).json()
        assert (me["username"], me["display_name"]) == ("ada", "Ada King")
        await api.as_user("admin")
        users = [u for u in (await api.get("/api/users")).json() if u["username"].startswith("ada")]
        assert [(u["username"], u["has_password"]) for u in users] == [("ada", False)]
        assert users[0]["last_login_at"] is not None


async def test_a_new_identity_never_takes_over_a_local_user_by_default(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    async with signing_in() as api:
        await api.login("admin")
        viewer = next(u for u in (await api.get("/api/users")).json() if u["username"] == "viewer")
        await api.patch(f"/api/users/{viewer['id']}", {"email": "viewer@example.com"})
        await api.logout()

        await sign_in(api, idp, sub="u-other", preferred_username="viewer",
                      email="viewer@example.com")  # fmt: skip
        me = (await api.get("/api/auth/me")).json()
        assert (me["username"], me["email"], me["teams"]) == ("viewer-2", None, [])
        await api.logout()
        # "Ada Lovelace <ada@contoso.com>" without a preferred_username, at another provider
        # where it is a UPN: the part before the @, made to fit.
        await sign_in(api, idp, sub="u-3", preferred_username=None, email="José.Ñu@contoso.com")
        assert (await api.get("/api/auth/me")).json()["username"] == "jose.nu"


async def test_linking_by_username_moves_local_users_but_never_an_administrator(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    async with signing_in(link_existing="username") as api:
        await sign_in(api, idp, sub="u-editor", preferred_username="Editor")
        me = (await api.get("/api/auth/me")).json()
        assert (me["username"], [t["name"] for t in me["teams"]]) == ("editor", ["Editors"])
        await api.logout()
        await api.login("editor")  # the password still works too
        await api.logout()

        await sign_in(api, idp, sub="u-mallory", preferred_username="admin")
        me = (await api.get("/api/auth/me")).json()
        assert (me["username"], me["is_admin"]) == ("admin-2", False)


async def test_linking_by_email_needs_an_address_the_provider_verified(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    async with signing_in(link_existing="email") as api:
        await api.login("admin")
        users = {u["username"]: u for u in (await api.get("/api/users")).json()}
        await api.patch(f"/api/users/{users['viewer']['id']}", {"email": "vi@example.com"})
        await api.logout()

        await sign_in(api, idp, sub="u-1", preferred_username="vi",
                      email="vi@example.com", email_verified=False)  # fmt: skip
        assert (await api.get("/api/auth/me")).json()["username"] == "vi"
        await api.logout()
        await sign_in(api, idp, sub="u-2", preferred_username="v", email="VI@example.com")
        assert (await api.get("/api/auth/me")).json()["username"] == "viewer"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        pytest.param({"aud": "someone-else"}, "Invalid claim: 'aud'", id="another audience"),
        pytest.param(
            {"aud": [CLIENT_ID, "x"], "azp": "x"}, "another client (azp)", id="azp another"
        ),
        pytest.param({"iss": "https://evil.example.com"}, "Invalid claim: 'iss'", id="issuer"),
        pytest.param({"nonce": "replayed"}, "Invalid claim: 'nonce'", id="another nonce"),
        pytest.param({"exp": 1_000_000_000, "iat": 999_999_000}, "expired", id="expired"),
        pytest.param({"sub": None}, "Missing claim: 'sub'", id="no subject"),
    ],
)
async def test_an_id_token_not_issued_for_this_sign_in_is_refused(
    signing_in: Any, idp: FakeIdentityProvider, overrides: dict[str, Any], reason: str
) -> None:
    idp.token_overrides = overrides
    async with signing_in() as api:
        assert reason in await refused_because(api, idp)


@pytest.mark.parametrize(
    ("key", "reason"), [("unpublished", "bad_signature"), ("hmac", "'HS256' is not allowed")]
)
async def test_an_id_token_not_signed_by_the_provider_is_refused(
    signing_in: Any, idp: FakeIdentityProvider, key: str, reason: str
) -> None:
    if key == "hmac":  # the client secret as the key: HS256 is never accepted
        idp.algorithm, idp.sign_with = "HS256", idp.hmac_key()
    else:  # the published key's id, another key
        idp.sign_with = RSAKey.generate_key(2048, parameters={"kid": "k1"})
    async with signing_in() as api:
        assert reason in await refused_because(api, idp)


async def test_a_callback_is_good_once_and_in_the_browser_that_started_it(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    async with signing_in() as api:
        # Login CSRF: a sign-in the attacker started, finished in the victim's browser
        # (which has one of its own going).
        theirs = await api.get(START)
        code, state = idp.authorize(theirs.headers["location"], sub="u-mallory")
        await api.get(START)
        assert failure(await api.get(CALLBACK, params={"code": code, "state": state})) == "failed"
        # Or in a browser with no sign-in going.
        started = await api.get(START)
        code, state = idp.authorize(started.headers["location"])
        api.client.cookies.clear()
        assert failure(await api.get(CALLBACK, params={"code": code, "state": state})) == "failed"
        assert (
            failure(await api.get(CALLBACK, params={"state": "made-up", "code": "x"})) == "failed"
        )
        assert (await api.get("/api/auth/me")).status_code == 401

        back = await sign_in(api, idp)
        replay = await api.get(CALLBACK, params=parse_qs(urlsplit(str(back.request.url)).query))
        assert failure(replay) == "failed"


async def test_what_goes_wrong_at_the_provider_says_so_on_the_sign_in_page(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    async with signing_in() as api:
        started = await api.get(START, params={"next": "/maps"})
        _, state = idp.authorize(started.headers["location"])
        cancelled = await api.get(CALLBACK, params={"error": "access_denied", "state": state})
        assert cancelled.headers["location"] == "/login?sso_error=cancelled&next=%2Fmaps"

        idp.refuse_codes = True
        assert "invalid_grant" in await refused_because(api, idp)
        idp.refuse_codes, idp.down = False, True
        assert failure(await sign_in(api, idp)) == "unavailable"


async def test_an_unreachable_provider_is_told_before_leaving(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    idp.down = True
    async with signing_in() as api:
        started = await api.get(START)
        assert failure(started) == "unavailable"
        idp.down = False  # discovery is read again at the next attempt
        assert (await sign_in(api, idp)).headers["location"] == "/"
        assert (await api.get("/api/auth/me")).status_code == 200
        assert (await api.get("/api/auth/oidc/elsewhere/start")).status_code == 404


async def test_a_deactivated_user_cannot_sign_in_through_the_provider(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    async with signing_in() as api:
        await sign_in(api, idp)
        ada = (await api.get("/api/auth/me")).json()
        await api.as_user("admin")
        await api.patch(f"/api/users/{ada['id']}", {"is_active": False})
        await api.logout()
        assert failure(await sign_in(api, idp)) == "inactive"


async def test_keys_rolled_at_the_provider_are_read_again_but_not_on_every_token(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    async with signing_in() as api:
        await sign_in(api, idp)
        assert idp.requests_to("/certs") == 1
        idp.rotate_keys()
        await api.logout()
        assert (await sign_in(api, idp)).headers["location"] == "/"
        assert idp.requests_to("/certs") == 2
        # A token naming a key the provider does not publish, just after: not read again.
        idp.sign_with = RSAKey.generate_key(2048, parameters={"kid": "unknown"})
        await api.logout()
        assert "No key for kid: 'unknown'" in await refused_because(api, idp)
        assert idp.requests_to("/certs") == 2
        assert idp.requests_to("/openid-configuration") == 1


async def test_the_redirect_uri_is_the_public_urls_when_there_is_one(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    async with signing_in() as api:
        started = await api.get(START)
        assert idp.redirect_uri(started.headers["location"]) == f"http://test{CALLBACK}"
    async with signing_in(settings={"public_url": "https://fm.example.com"}) as api:
        started = await api.get(START)
        assert idp.redirect_uri(started.headers["location"]) == f"https://fm.example.com{CALLBACK}"


async def test_the_discovery_can_be_read_where_the_server_reaches_the_provider(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    internal = "http://keycloak:8080/realms/plant"  # browsers go to ISSUER, the server here
    idp.backchannel = internal
    async with signing_in(discovery_url=f"{internal}/.well-known/openid-configuration") as api:
        started = await api.get(START)
        assert started.headers["location"].startswith(f"{ISSUER}/protocol/openid-connect/auth")
        code, state = idp.authorize(started.headers["location"])
        callback = await api.get(CALLBACK, params={"code": code, "state": state})
        assert callback.headers["location"] == "/"
    assert {r.url.host for r in idp.requests} == {"keycloak"}


async def test_the_discovery_read_elsewhere_must_still_name_the_issuer(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    idp.backchannel = "http://keycloak:8080/realms/plant"
    discovery = f"{idp.backchannel}/.well-known/openid-configuration"
    async with signing_in(issuer="https://other.example.com/r", discovery_url=discovery) as api:
        assert failure(await api.get(START)) == "unavailable"


@pytest.mark.parametrize("method", ["client_secret_post", "public"])
async def test_clients_authenticate_as_the_provider_asks(
    signing_in: Any, idp: FakeIdentityProvider, method: str
) -> None:
    provider: dict[str, Any] = {}
    if method == "public":
        idp.client_secret, provider["client_secret"] = None, None
    else:
        idp.auth_methods = ["client_secret_post"]
    async with signing_in(**provider) as api:
        assert (await sign_in(api, idp)).headers["location"] == "/"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("/views/logistics-agv?floor=A1", "/views/logistics-agv?floor=A1"),
        ("https://evil.example.com", "/"),
        ("//evil.example.com", "/"),
        ("/\\evil.example.com", "/"),
        ("/\t/evil.example.com", "/"),
        ("views", "/"),
    ],
)
def test_only_paths_of_this_site_are_where_a_sign_in_goes(value: str, expected: str) -> None:
    assert local_path(value) == expected


async def test_next_is_never_another_site(signing_in: Any, idp: FakeIdentityProvider) -> None:
    async with signing_in() as api:
        assert (await sign_in(api, idp, "//evil.example.com")).headers["location"] == "/"


# --- groups at the provider (step 8) ------------------------------------------------

GROUP_TEAMS = {"fm-editors": ["Editors"], "fm-viewers": "Viewers", "fm-ghosts": ["Ghosts"]}


async def teams_of(api: Api) -> list[str]:
    me = (await api.get("/api/auth/me")).json()
    return sorted(team["name"] for team in me["teams"])


async def test_the_providers_groups_decide_the_teams_they_name_at_every_sign_in(
    signing_in: Any, idp: FakeIdentityProvider, engine: AsyncEngine
) -> None:
    async with signing_in(group_teams=GROUP_TEAMS) as api:
        with capture_logs() as logs:
            await sign_in(api, idp, groups=["fm-editors", "not-mapped"])
        assert await teams_of(api) == ["Editors"]
        me = (await api.get("/api/auth/me")).json()
        assert me["can_create_maps"] is True  # what the team gives
        [missing] = [e for e in logs if e["event"] == "group_teams names teams that do not exist"]
        assert missing["teams"] == ["Ghosts"]

        # A team the provider does not name is FloorMesh's to manage.
        await api.as_user("admin")
        night = (await api.post("/api/teams", {"name": "Night shift", "access": "read"})).json()
        assert (await api.put(f"/api/teams/{night['id']}/members/{me['id']}")).status_code == 200
        await api.logout()

        # Moved to another group at the provider: the next sign-in says so.
        await sign_in(api, idp, groups=["fm-viewers"])
        assert await teams_of(api) == ["Night shift", "Viewers"]
        me = (await api.get("/api/auth/me")).json()
        assert me["can_create_maps"] is False
        await api.logout()
        with capture_logs() as logs:
            await sign_in(api, idp, groups=None)  # no claim at all: in no group
        assert await teams_of(api) == ["Night shift"]
        assert any("no groups claim" in e["event"] for e in logs)

        await api.as_user("admin")
        [ada] = [u for u in (await api.get("/api/users")).json() if u["username"] == "ada"]
        assert ada["identity_providers"] == ["plant"]
    by_the_provider = text(
        "SELECT DISTINCT action FROM audit_log WHERE details->>'provider' = 'plant'"
    )
    async with engine.connect() as connection:
        actions = set((await connection.scalars(by_the_provider)).all())
    assert actions == {"user.create", "team.member_add", "team.member_remove"}


async def test_the_providers_groups_can_make_administrators_and_undo_it(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    async with signing_in(admin_groups=["fm-admins"]) as api:
        await sign_in(api, idp, groups=["fm-admins"])
        assert (await api.get("/api/auth/me")).json()["is_admin"] is True
        assert (await api.get("/api/users")).status_code == 200
        await api.logout()
        await sign_in(api, idp, groups=[])
        assert (await api.get("/api/auth/me")).json()["is_admin"] is False
        assert (await api.get("/api/users")).status_code == 403


async def test_passwords_can_be_for_administrators_only(
    signing_in: Any, idp: FakeIdentityProvider
) -> None:
    async with signing_in(settings={"auth_local_sign_in": "administrators"}) as api:
        config = (await api.get("/api/auth/config")).json()
        assert config["local_sign_in"] == "administrators"
        refused = await api.post("/api/auth/login", {"identifier": "viewer", "password": "segreta"})
        assert refused.status_code == 401
        await api.login("admin")  # the way in when the provider is down
        await api.logout()
        assert (await sign_in(api, idp)).headers["location"] == "/"
