"""Password hashing with Argon2id."""

import re
from functools import cache
from typing import Final

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_PASSWORD_LENGTH: Final = 8

_hasher = PasswordHasher()


class WeakPasswordError(ValueError):
    pass


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Check a password; `None` hashes (no local password) never match.

    When there is no hash to check, a dummy verification still runs, so that
    response times do not reveal which accounts exist.
    """
    try:
        return (
            _hasher.verify(password_hash or _dummy_hash(), password) and password_hash is not None
        )
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def check_password_policy(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPasswordError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    if not re.search(r"\S", password):
        raise WeakPasswordError("password must not be blank")


def _dummy_hash() -> str:
    return _dummy_hash_for(_hasher)


@cache
def _dummy_hash_for(hasher: PasswordHasher) -> str:
    # Hashed with the same parameters as real accounts, so that it costs the same.
    return hasher.hash("floormesh-timing-equalizer")
