"""External issuers' tokens as bearers on REST and GraphQL (ADR 0034)."""

import asyncio
from typing import Any

import pytest
from structlog.testing import capture_logs

from floormesh.api.deps import SESSION_COOKIE
from tests.api.conftest import Api
from tests.auth.fake_issuer import FakeIssuer, bearer


async def test_a_token_signs_its_bearer_in_and_its_groups_make_the_teams(
    trusting: Any, issuer: FakeIssuer
) -> None:
    async with trusting() as api:
        me = await api.get("/api/auth/me", headers=bearer(issuer.token()))
        assert me.status_code == 200, me.text
        user = me.json()
        assert (user["username"], user["display_name"], user["email"]) == (
            "ada", "Ada Lovelace", "ada@example.com",
        )  # fmt: skip
        assert [team["name"] for team in user["teams"]] == ["Editors"]
        assert not user["is_admin"]

        # Out of the group with the next token: out of the team.
        me = await api.get("/api/auth/me", headers=bearer(issuer.token(groups=["others"])))
        assert me.json()["teams"] == []
        assert me.json()["id"] == user["id"]


async def test_admin_groups_make_administrators(trusting: Any, issuer: FakeIssuer) -> None:
    async with trusting(admin_groups=["it-admins"]) as api:
        me = await api.get("/api/auth/me", headers=bearer(issuer.token(groups=["it-admins"])))
        assert me.json()["is_admin"]
        assert (
            await api.get("/api/users", headers=bearer(issuer.token(groups=["it-admins"])))
        ).status_code == 200


async def test_graphql_takes_the_bearer_too(trusting: Any, issuer: FakeIssuer) -> None:
    async with trusting() as api:
        response = await api.client.post(
            "/graphql", json={"query": "{ me { username } }"}, headers=bearer(issuer.token())
        )
        assert response.json()["data"]["me"]["username"] == "ada"


@pytest.mark.parametrize(
    "claims",
    [{"aud": "another-app"}, {"iss": "https://elsewhere.example.com"}, {"exp": 1_000_000_000}],
    ids=["audience", "issuer", "expired"],
)
async def test_tokens_not_for_this_server_are_refused(
    trusting: Any, issuer: FakeIssuer, claims: dict[str, Any]
) -> None:
    async with trusting() as api:
        with capture_logs() as logs:
            response = await api.get("/api/auth/me", headers=bearer(issuer.token(**claims)))
        assert response.status_code == 401
        assert any(entry["event"] == "bearer token refused" for entry in logs)
        assert (await api.get("/api/users", headers=bearer(issuer.token()))).status_code == 403


async def test_without_issuers_a_token_is_nobody(api: Api) -> None:
    issuer = FakeIssuer()
    assert (await api.get("/api/auth/me", headers=bearer(issuer.token()))).status_code == 401


async def test_a_token_in_the_session_cookie_counts_for_nothing(
    trusting: Any, issuer: FakeIssuer
) -> None:
    async with trusting() as api:
        api.client.cookies.set(SESSION_COOKIE, issuer.token())
        assert (await api.get("/api/auth/me")).status_code == 401


async def test_a_deactivated_user_is_refused_whatever_the_token_says(
    trusting: Any, issuer: FakeIssuer
) -> None:
    async with trusting() as api:
        me = await api.get("/api/auth/me", headers=bearer(issuer.token()))
        await api.as_user("admin")
        assert (
            await api.patch(f"/api/users/{me.json()['id']}", {"is_active": False})
        ).status_code == 200
        await api.logout()
        same = issuer.token()
        assert (await api.get("/api/auth/me", headers=bearer(same))).status_code == 401


async def test_a_token_is_checked_once_its_user_kept_until_it_expires(
    trusting: Any, issuer: FakeIssuer
) -> None:
    async with trusting() as api:
        token = issuer.token()
        with capture_logs() as logs:
            for _ in range(3):
                assert (await api.get("/api/auth/me", headers=bearer(token))).status_code == 200
            assert (
                await api.get("/api/auth/me", headers=bearer(issuer.token()))
            ).status_code == 200
        assert sum(entry["event"] == "signed in with a token" for entry in logs) == 2
        assert issuer.jwks_reads() == 1


async def test_requests_at_once_with_a_new_token_make_one_user(
    trusting: Any, issuer: FakeIssuer
) -> None:
    async with trusting() as api:
        token = issuer.token(sub="grace", name="Grace Hopper", email="grace@example.com")
        answers = await asyncio.gather(
            *(api.get("/api/auth/me", headers=bearer(token)) for _ in range(5))
        )
        assert {answer.status_code for answer in answers} == {200}
        assert len({answer.json()["id"] for answer in answers}) == 1


async def test_a_bearer_needs_no_csrf_header(trusting: Any, issuer: FakeIssuer) -> None:
    async with trusting(admin_groups=["it-admins"]) as api:
        response = await api.client.post(
            "/api/teams",
            json={"name": "Night shift", "access": "read"},
            headers=bearer(issuer.token(groups=["it-admins"])),
        )
        assert response.status_code == 201, response.text


async def test_an_existing_user_is_linked_by_username_when_asked(
    trusting: Any, issuer: FakeIssuer
) -> None:
    async with trusting(link_existing="username") as api:
        me = await api.get("/api/auth/me", headers=bearer(issuer.token(sub="editor")))
        assert me.json()["username"] == "editor"
        assert me.json()["has_password"]  # the demo's local user, now also signed in by token
