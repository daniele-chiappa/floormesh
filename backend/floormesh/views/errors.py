"""Errors raised by the map, view and share services; the API maps them to HTTP."""

from typing import ClassVar


class DomainError(Exception):
    status: ClassVar[int] = 400


class NotFoundError(DomainError):
    """Unknown, or not visible to the caller: the two are indistinguishable on purpose."""

    status = 404


class ForbiddenError(DomainError):
    """Visible to the caller, but the action needs more access."""

    status = 403


class ConflictError(DomainError):
    status = 409


class InvalidError(DomainError):
    status = 422


class StaleRevisionError(DomainError):
    """The resource changed since the caller read it."""

    status = 412


class PasswordRequiredError(DomainError):
    """A share link is protected and no (correct) password was given."""

    status = 401


class TooLargeError(DomainError):
    status = 413


class RateLimitedError(DomainError):
    """Too many requests of one kind in a short time; try again later."""

    status = 429
