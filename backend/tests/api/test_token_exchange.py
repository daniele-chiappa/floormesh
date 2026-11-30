"""An external token exchanged for a session bound to it (ADR 0034)."""

import asyncio
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from floormesh.api.deps import CSRF_HEADER, SESSION_COOKIE
from tests.api.conftest import Api
from tests.api.test_ws_api import ws
from tests.auth.fake_issuer import FakeIssuer, bearer

EXCHANGE = "/api/auth/token-exchange"
DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


async def exchange(api: Api, token: str) -> Any:
    return await api.client.post(EXCHANGE, headers=bearer(token))


def cookie(api: Api) -> str | None:
    return api.client.cookies.get(SESSION_COOKIE)


async def test_a_token_becomes_a_session_ending_soon_after_it(
    trusting: Any, issuer: FakeIssuer
) -> None:
    async with trusting() as api:
        token = issuer.token(lifetime=600)
        response = await exchange(api, token)
        assert response.status_code == 200, response.text
        body = response.json()
        assert (body["user"]["username"], body["renewed"]) == ("ada", False)
        exp = int(time.time()) + 600
        ends = datetime.fromisoformat(body["expires_at"]).timestamp()
        assert exp + 300 - 5 <= ends <= exp + 300 + 5  # its exp and 5 minutes of grace
        max_age = int(response.headers["set-cookie"].split("Max-Age=")[1].split(";")[0])
        assert 895 <= max_age <= 900
        # The cookie alone now signs in: the page needs no bearer any more.
        assert (await api.get("/api/auth/me")).json()["username"] == "ada"


async def test_a_token_is_exchanged_once(trusting: Any, issuer: FakeIssuer) -> None:
    async with trusting() as api:
        token = issuer.token()
        assert (await exchange(api, token)).status_code == 200
        api.client.cookies.clear()
        assert (await exchange(api, token)).status_code == 401


async def test_without_a_newer_token_the_session_ends(trusting: Any, issuer: FakeIssuer) -> None:
    async with trusting(leeway=0, session_grace=0) as api:
        assert (await exchange(api, issuer.token(lifetime=5))).status_code == 200
        assert (await api.get("/api/auth/me")).status_code == 200
        await asyncio.sleep(5.5)
        assert (await api.get("/api/auth/me")).status_code == 401


async def test_a_newer_token_renews_the_same_session(trusting: Any, issuer: FakeIssuer) -> None:
    async with trusting(leeway=0, session_grace=0) as api:
        assert (await exchange(api, issuer.token(lifetime=5))).status_code == 200
        first = cookie(api)
        renewed = await exchange(api, issuer.token(lifetime=600))
        assert renewed.json()["renewed"] is True
        assert cookie(api) == first
        assert "Max-Age=" in renewed.headers["set-cookie"]  # the cookie lasts longer too
        await asyncio.sleep(5.5)
        assert (await api.get("/api/auth/me")).status_code == 200


async def test_someone_elses_token_in_the_same_browser_ends_their_session(
    trusting: Any, issuer: FakeIssuer
) -> None:
    async with trusting() as api:
        assert (await exchange(api, issuer.token())).status_code == 200
        ada = cookie(api)
        grace = await exchange(api, issuer.token(sub="grace", name="Grace", email="g@example.com"))
        assert (grace.json()["user"]["username"], grace.json()["renewed"]) == ("grace", False)
        assert cookie(api) != ada
        api.client.cookies.set(SESSION_COOKIE, ada or "")
        assert (await api.get("/api/auth/me")).status_code == 401


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer fmt_" + "a" * 43}, {"Authorization": "Basic YWRhOng="}],
    ids=["none", "api-token", "basic"],
)
async def test_only_an_issuers_token_is_exchanged(
    trusting: Any, issuer: FakeIssuer, headers: dict[str, str]
) -> None:
    async with trusting() as api:
        csrf = {CSRF_HEADER: "1"}  # without a bearer, it takes one to reach the endpoint
        assert (await api.client.post(EXCHANGE, headers=headers | csrf)).status_code == 401


async def test_refused_tokens_and_unreachable_issuers(trusting: Any, issuer: FakeIssuer) -> None:
    async with trusting() as api:
        assert (await exchange(api, issuer.token(aud="another-app"))).status_code == 401
        issuer.rotate_keys()  # its keys must be read again, and it is down
        issuer.down = True
        assert (await exchange(api, issuer.token())).status_code == 503


async def test_no_issuers_no_exchange(api: Api) -> None:
    assert (await exchange(api, FakeIssuer().token())).status_code == 401


async def test_the_live_views_of_a_session_close_once_it_ends(
    trusting: Any, issuer: FakeIssuer
) -> None:
    app = {"demo_site_dir": DEMO, "ws_revalidate_interval": 0.2}
    async with trusting(app, leeway=0, session_grace=0) as api:
        assert (await exchange(api, issuer.token(lifetime=5))).status_code == 200
        async with ws(api) as client:
            await client.send({"type": "subscribe", "view": "logistics-agv"})
            assert (await client.receive())["type"] == "snapshot"
            await asyncio.sleep(5.5)  # past the token's end, and a periodic check
            messages = await client.until_closed()
        assert (messages[-1]["code"], messages[-1]["message"]) == (
            "access_ended",
            "the session ended",
        )
