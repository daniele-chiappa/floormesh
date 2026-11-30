"""The identity providers and token issuers, with the teams their groups make, for the
administrators' Users and teams page (ADR 0030, ADR 0034)."""

from typing import Any

from floormesh.settings import OidcProviderSettings
from tests.auth.fake_issuer import FakeIssuer

PLANT = OidcProviderSettings(
    name="plant",
    label="Plant account",
    issuer="https://sso.example.com/realms/plant",
    client_id="floormesh",
    group_teams={"/plant/editors": ("Editors",)},
    admin_groups=("/plant/it",),
)


async def test_administrators_see_where_people_sign_in_from_and_what_groups_make(
    trusting: Any, issuer: FakeIssuer
) -> None:
    async with trusting(
        {"oidc_providers": (PLANT,)},
        group_teams={"floormesh-editors": "Editors", "floormesh-night": "Night shift"},
        login={"url": "https://auth.example.com/auth/login", "label": "Intranet"},
    ) as api:
        await api.as_user("admin")
        sources = (await api.get("/api/identity-sources")).json()
        assert sources == [
            {
                "name": "plant",
                "kind": "oidc",
                "label": "Plant account",
                "groups_claim": "groups",
                "group_teams": {"/plant/editors": ["Editors"]},
                "admin_groups": ["/plant/it"],
                "missing_teams": [],
            },
            {
                "name": "corp",
                "kind": "jwt",
                "label": "Intranet",
                "groups_claim": "groups",
                "group_teams": {
                    "floormesh-editors": ["Editors"],
                    "floormesh-night": ["Night shift"],
                },
                "admin_groups": [],
                "missing_teams": ["Night shift"],
            },
        ]
        await api.as_user("editor")
        assert (await api.get("/api/identity-sources")).status_code == 403
