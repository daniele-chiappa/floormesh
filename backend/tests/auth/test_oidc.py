"""The parts of an OpenID Connect sign-in that need no provider (ADR 0030)."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from floormesh.auth.oidc import Identity, SignIns, code_challenge, username_for


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 9, 29, 8, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def test_a_sign_in_in_progress_is_taken_once() -> None:
    sign_ins = SignIns()
    state, sign_in = sign_ins.begin("plant", "https://fm/cb", "/views")
    other, _ = sign_ins.begin("plant", "https://fm/cb", "/")
    assert state != other
    assert len(state) >= 43
    assert sign_ins.take(state) == sign_in
    assert sign_ins.take(state) is None
    assert sign_in.nonce != sign_in.verifier
    assert 43 <= len(sign_in.verifier) <= 128  # RFC 7636


def test_sign_ins_expire_and_the_oldest_make_room() -> None:
    clock = Clock()
    sign_ins = SignIns(clock=clock, limit=3)
    stale, _ = sign_ins.begin("plant", "u", "/")
    clock.now += timedelta(minutes=10)
    assert sign_ins.take(stale) is None  # 10 minutes: expired
    first, _ = sign_ins.begin("plant", "u", "/")
    others = [sign_ins.begin("plant", "u", "/")[0] for _ in range(3)]
    assert len(sign_ins) == 3
    assert sign_ins.take(first) is None
    assert all(sign_ins.take(state) is not None for state in others)


def test_expired_sign_ins_are_let_go_of() -> None:
    clock = Clock()
    sign_ins = SignIns(clock=clock)
    for _ in range(5):
        sign_ins.begin("plant", "u", "/")
    clock.now += timedelta(minutes=11)
    sign_ins.begin("plant", "u", "/")
    assert len(sign_ins) == 1


def test_the_pkce_challenge_is_rfc_7636s() -> None:
    # RFC 7636, appendix B.
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert code_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


@pytest.mark.parametrize(
    ("claims", "username"),
    [
        ({"preferred_username": "Ada"}, "ada"),
        ({"preferred_username": "ada.lovelace@contoso.com"}, "ada.lovelace"),  # an Entra UPN
        ({"preferred_username": "Zoë Ñúñez"}, "zoe-nunez"),
        ({"email": "grace@example.com"}, "grace"),
        ({"preferred_username": "  ", "email": "-x-@example.com"}, "x"),
        ({"preferred_username": "日本"}, "f81d4fae-7dec"),  # nothing left: the subject
        ({"preferred_username": "日本", "email": "日本@example.com"}, "f81d4fae-7dec"),
        ({"upn": "kurt@corp"}, "f81d4fae-7dec"),
    ],
)
def test_usernames_are_made_to_fit(claims: dict[str, Any], username: str) -> None:
    identity = Identity(provider="plant", subject="f81d4fae-7dec", claims=claims)
    assert username_for(identity, "preferred_username") == username


def test_the_username_claim_is_configurable() -> None:
    identity = Identity(provider="p", subject="s", claims={"upn": "Kurt@corp", "email": "k@x"})
    assert username_for(identity, "upn") == "kurt"


def test_an_identity_says_who_it_is() -> None:
    identity = Identity(
        provider="p",
        subject="s",
        claims={"given_name": "Ada", "family_name": "Lovelace", "email": "a@x",
                "email_verified": "true"},
    )  # fmt: skip
    assert identity.display_name == "Ada Lovelace"
    assert identity.email == "a@x"
    assert identity.email_verified is False  # only a JSON true counts
    assert Identity(provider="p", subject="s", claims={}).display_name is None
