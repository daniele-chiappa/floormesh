"""The development token service (deploy/dev/token-service/) run in the tests' process,
as the issuer FloorMesh talks to."""

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx

from floormesh.settings import JwtIssuerSettings

SERVICE = (
    Path(__file__).resolve().parents[3] / "deploy" / "dev" / "token-service" / "token_service.py"
)
ISSUER = "http://localhost:8190"
"""As scripts/dev-jwt.sh has it, browsers reaching the host as localhost."""

JWKS_URL = "http://token-service:8000/.well-known/jwks.json"
LOGIN_URL = "http://token-service:8000/auth/login"
TOKEN_URL = "http://token-service:8000/oauth/token"


def load_service() -> ModuleType:
    spec = importlib.util.spec_from_file_location("token_service", SERVICE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def new_service() -> Any:
    """A fresh service: its own key, no sessions, no failures counted."""
    module = load_service()
    return module.create_app(module.Config(issuer=ISSUER))


def client_of(app: Any) -> httpx.AsyncClient:
    """A client reaching the service whatever the host, as the backend's would."""
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://token-service:8000"
    )


def dev_jwt_issuer(**settings: Any) -> JwtIssuerSettings:
    """The issuer `dev-jwt` as scripts/dev-jwt.sh configures it; `settings` change it."""
    config: dict[str, Any] = {
        "name": "dev-jwt",
        "issuer": ISSUER,
        "audiences": ("floormesh",),
        "jwks_url": JWKS_URL,
        "email_verified": True,
        "group_teams": {
            "floormesh-editors": ("Editors",),
            "floormesh-operators": ("Operators",),
            "floormesh-viewers": ("Viewers",),
        },
        "admin_groups": ("floormesh-admins",),
    }
    return JwtIssuerSettings.model_validate(config | settings)
