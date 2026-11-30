"""Settings from the environment, and from files (`FLOORMESH_<NAME>_FILE`, for secrets)."""

import json
import re
from pathlib import Path

import pytest
from pydantic_settings import SettingsError

from floormesh.settings import OidcProviderSettings, Settings


def secret(tmp_path: Path, name: str, value: str) -> str:
    path = tmp_path / name
    path.write_text(value + "\n")  # as editors and `echo` write it
    return str(path)


def test_any_setting_may_come_from_a_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLOORMESH_SECRET_KEY_FILE", secret(tmp_path, "key", "s3cr3t"))
    monkeypatch.setenv("FLOORMESH_WS_TICK_FILE", secret(tmp_path, "tick", "200ms"))
    monkeypatch.setenv(
        "FLOORMESH_ALLOWED_ORIGINS_FILE", secret(tmp_path, "o", "https://a, https://b/")
    )
    settings = Settings()
    assert settings.secret_key is not None
    assert settings.secret_key.get_secret_value() == "s3cr3t"  # the line end left out
    assert settings.ws_tick.total_seconds() == 0.2
    assert settings.allowed_origins == ("https://a", "https://b")


def test_json_settings_from_a_file_are_decoded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "FLOORMESH_HISTORY_KINDS_RETENTION_FILE", secret(tmp_path, "k", '{"person": "7d"}')
    )
    assert Settings().history_kinds_retention["person"].days == 7


def test_a_variable_and_its_file_both_set_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLOORMESH_SECRET_KEY", "one")
    monkeypatch.setenv("FLOORMESH_SECRET_KEY_FILE", secret(tmp_path, "key", "other"))
    with pytest.raises(SettingsError, match="FLOORMESH_SECRET_KEY or FLOORMESH_SECRET_KEY_FILE"):
        Settings()


def test_a_missing_file_says_which(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLOORMESH_SECRET_KEY_FILE", "/run/secrets/nowhere")
    with pytest.raises(SettingsError, match="FLOORMESH_SECRET_KEY_FILE"):
        Settings()


def test_the_database_password_apart_from_its_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLOORMESH_DATABASE_URL", "postgresql+asyncpg://floormesh@db:5432/floormesh")
    monkeypatch.setenv("FLOORMESH_DATABASE_PASSWORD_FILE", secret(tmp_path, "pw", "p@ss/word"))
    url = Settings().database_url
    assert url is not None
    assert (
        url.get_secret_value() == "postgresql+asyncpg://floormesh:p%40ss%2Fword@db:5432/floormesh"
    )


# --- the production profile ------------------------------------------------------------

SAFE = {
    "env": "production",
    "public_url": "https://floormesh.example.com/",
    "secret_key": "k" * 32,
    "s3_secret_key": "s" * 40,
    "database_url": "postgresql+asyncpg://floormesh:long-and-random@db/floormesh",
}


def test_safe_production_settings_have_no_problem() -> None:
    settings = Settings(**SAFE)  # type: ignore[arg-type]
    assert settings.production_problems() == []
    assert settings.public_url == "https://floormesh.example.com"  # the trailing / dropped
    assert settings.trusted_origins == ("https://floormesh.example.com",)
    assert settings.graphql_ide is False  # off in production, unless asked for
    assert Settings(**SAFE | {"graphql_ide": True}).graphql_ide is True  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"public_url": None}, "FLOORMESH_PUBLIC_URL is not set"),
        ({"public_url": "http://floormesh.lan"}, "plain HTTP, and sessions need HTTPS"),
        ({"secret_key": "short"}, "FLOORMESH_SECRET_KEY is missing or shorter than 16"),
        ({"secret_key": None}, "FLOORMESH_SECRET_KEY is missing"),
        (
            {"s3_secret_key": "floormesh-dev-only"},
            "FLOORMESH_S3_SECRET_KEY is a development default",
        ),
        (
            {"database_url": "postgresql+asyncpg://floormesh:floormesh@db/floormesh"},
            "the database password is a development default",
        ),
        ({"demo_seed": True}, "the demo is on"),
        (
            {
                "oidc_providers": [
                    {"name": "sso", "label": "SSO", "issuer": "http://sso.lan/r", "client_id": "fm"}
                ]
            },
            "the identity provider 'sso' is not reached over HTTPS",
        ),
        (
            {
                "oidc_providers": [
                    {
                        "name": "sso",
                        "label": "SSO",
                        "issuer": "https://sso.example.com/r",
                        "discovery_url": "http://sso:8080/r/.well-known/openid-configuration",
                        "client_id": "fm",
                    }
                ]
            },
            "the identity provider 'sso' is not reached over HTTPS (http://sso:8080",
        ),
        (
            {
                "jwt_issuers": [
                    {
                        "name": "corp",
                        "issuer": "https://auth.lan",
                        "audiences": ["fm"],
                        "jwks_url": "http://auth:8000/.well-known/jwks.json",
                    }
                ]
            },
            "the JWT issuer 'corp' has its keys read over plain HTTP",
        ),
    ],
)
def test_unsafe_production_settings_are_named(change: dict[str, object], problem: str) -> None:
    problems = Settings(**SAFE | change).production_problems()  # type: ignore[arg-type]
    assert any(problem in p for p in problems), problems


def test_plain_http_is_accepted_when_cookies_are_not_secure_on_purpose() -> None:
    settings = Settings(**SAFE | {"public_url": "http://floormesh.lan", "cookie_secure": False})  # type: ignore[arg-type]
    assert settings.production_problems() == []


@pytest.mark.parametrize(
    "url", ["ftp://x", "https://x/floormesh", "https://x/?a=1", "x.example.com"]
)
def test_a_public_url_is_an_origin(url: str) -> None:
    with pytest.raises(ValueError, match="without a path"):
        Settings(public_url=url)


PROVIDER = json.dumps(
    {
        "name": "plant",
        "label": "Plant account",
        "issuer": "https://sso.example.com/realms/plant/",
        "client_id": "floormesh",
        "client_secret": "from a secret file",
        "scopes": ["profile"],
    }
)


def test_identity_providers_come_from_json_best_in_a_secret_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLOORMESH_OIDC_PROVIDERS_FILE", secret(tmp_path, "oidc", f"[{PROVIDER}]"))
    [provider] = Settings().oidc_providers
    assert provider.issuer == "https://sso.example.com/realms/plant/"  # as ID tokens say it
    assert provider.client_secret is not None
    assert provider.client_secret.get_secret_value() == "from a secret file"
    assert provider.scopes == ("openid", "profile")  # openid is always asked for
    assert (provider.username_claim, provider.link_existing) == ("preferred_username", "none")
    monkeypatch.delenv("FLOORMESH_OIDC_PROVIDERS_FILE")
    monkeypatch.setenv("FLOORMESH_OIDC_PROVIDERS", f"[{PROVIDER}]")
    assert Settings().oidc_providers[0].name == "plant"


@pytest.mark.parametrize(
    ("providers", "problem"),
    [
        (f"[{PROVIDER}, {PROVIDER}]", "provider names must be different"),
        (f"[{PROVIDER.replace('plant', 'local', 1)}]", "the password sign-in's name"),
        (f"[{PROVIDER.replace('plant', 'Plant A', 1)}]", "should match pattern"),
        (f"[{PROVIDER.replace('https://sso', 'sso', 1)}]", "http(s) URL"),
        (f'[{PROVIDER[:-1]}, "lnk": 1}}]', "Extra inputs are not permitted"),
    ],
)
def test_identity_providers_are_checked(
    monkeypatch: pytest.MonkeyPatch, providers: str, problem: str
) -> None:
    monkeypatch.setenv("FLOORMESH_OIDC_PROVIDERS", providers)
    with pytest.raises(ValueError, match=re.escape(problem)):
        Settings()


ISSUER = json.dumps(
    {
        "name": "corp",
        "issuer": "https://auth.example.com",
        "audiences": ["floormesh"],
        "jwks_url": "https://auth.example.com/.well-known/jwks.json",
    }
)


def test_jwt_issuers_come_from_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLOORMESH_JWT_ISSUERS", f"[{ISSUER}]")
    [issuer] = Settings().jwt_issuers
    assert (issuer.username_claim, issuer.leeway) == ("sub", 60)
    assert issuer.algorithms == ("EdDSA", "Ed25519", "ES256", "RS256")


@pytest.mark.parametrize(
    ("issuers", "providers", "problem"),
    [
        (f"[{ISSUER}, {ISSUER}]", "[]", "issuer names must be different"),
        (f"[{ISSUER.replace('corp', 'local', 1)}]", "[]", "the password sign-in's name"),
        (f"[{ISSUER}, {ISSUER.replace('corp', 'corp-2', 1)}]", "[]", "the same `issuer`"),
        (f"[{ISSUER.replace('corp', 'plant', 1)}]", f"[{PROVIDER}]", "a JWT issuer's: ['plant']"),
        (f"[{ISSUER.replace('"floormesh"', '', 1)}]", "[]", "at least 1 item"),
    ],
)
def test_jwt_issuers_are_checked(
    monkeypatch: pytest.MonkeyPatch, issuers: str, providers: str, problem: str
) -> None:
    monkeypatch.setenv("FLOORMESH_JWT_ISSUERS", issuers)
    monkeypatch.setenv("FLOORMESH_OIDC_PROVIDERS", providers)
    with pytest.raises(ValueError, match=re.escape(problem)):
        Settings()


def test_groups_map_to_one_team_or_several() -> None:
    provider = OidcProviderSettings.model_validate(
        json.loads(PROVIDER) | {"group_teams": {"a": "Logistics", "b": ["Safety", "Night"]}}
    )
    assert provider.group_teams == {"a": ("Logistics",), "b": ("Safety", "Night")}


def test_passwords_for_administrators_only_need_a_provider_for_the_others() -> None:
    with pytest.raises(ValueError, match="needs an identity provider"):
        Settings(auth_local_sign_in="administrators")
    provider = OidcProviderSettings.model_validate_json(PROVIDER)
    settings = Settings(auth_local_sign_in="administrators", oidc_providers=(provider,))
    assert settings.auth_local_sign_in == "administrators"
