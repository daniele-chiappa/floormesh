"""Password providers.

A *password provider* checks an identifier and a password: the local database
now, a directory service such as LDAP later (which typically knows usernames,
not e-mail addresses). Signing in through an identity provider in the browser
(OpenID Connect: Keycloak, Entra ID, Google Workspace) is `floormesh.auth.oidc`.
"""

import uuid
from dataclasses import dataclass
from typing import Protocol

from floormesh.auth.directory import Directory
from floormesh.auth.models import LoginField
from floormesh.auth.passwords import hash_password, needs_rehash, verify_password


@dataclass(frozen=True, slots=True)
class Authenticated:
    user_id: uuid.UUID
    provider: str


class PasswordProvider(Protocol):
    name: str

    async def authenticate(self, identifier: str, password: str) -> Authenticated | None:
        """The user the credentials belong to, or `None`. Must not reveal which part was wrong."""
        ...


class LocalPasswordProvider:
    """Users and Argon2 hashes stored in FloorMesh's own database."""

    name = "local"

    def __init__(
        self, directory: Directory, login_field: LoginField, *, admins_only: bool = False
    ) -> None:
        self._directory = directory
        self.login_field = login_field
        self.admins_only = admins_only
        """Only administrators sign in with a password (the others through a provider)."""

    async def authenticate(self, identifier: str, password: str) -> Authenticated | None:
        user = await self._directory.find_login(identifier, self.login_field)
        stored = user.password_hash if user is not None else None
        if not verify_password(stored, password) or user is None or stored is None:
            return None
        if self.admins_only and not user.is_admin:
            return None
        rehashed = hash_password(password) if needs_rehash(stored) else None
        await self._directory.record_login(user.id, rehashed)
        return Authenticated(user_id=user.id, provider=self.name)
