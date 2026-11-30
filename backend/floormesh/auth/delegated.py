"""Signing in on FloorMesh's own form with an issuer's accounts (ADR 0034).

The username and the password go to the issuer's login endpoint, as JSON or as the
OAuth 2.0 password grant; the access token it gives back is checked as any of its
tokens. FloorMesh keeps no refresh token: the session lasts the issuer's `max_age`.
"""

from datetime import timedelta
from typing import Any, Final
from urllib.parse import quote

import httpx

from floormesh.auth.issuers import Bearer, IssuerUnavailableError, JwtIssuer, TokenRejectedError
from floormesh.settings import JwtLoginSettings

RETRY_AFTER: Final = timedelta(minutes=1)
"""How long to wait when the issuer throttles without saying (`Retry-After`)."""


class DelegatedLoginError(Exception):
    """Signing in at the issuer did not work; the message is for the server's log."""


class CredentialsRefusedError(DelegatedLoginError):
    """The issuer refused the username or the password."""


class IssuerThrottledError(DelegatedLoginError):
    """The issuer refuses more attempts for now (429), before the directory locks the
    account."""

    def __init__(self, retry_after: timedelta) -> None:
        super().__init__(f"the issuer throttles, retry in {retry_after}")
        self.retry_after = retry_after


class LoginUnavailableError(DelegatedLoginError):
    """The issuer could not be reached, or did not answer as configured."""


class DelegatedLogin:
    """An issuer's accounts on the sign-in form."""

    def __init__(self, issuer: JwtIssuer, settings: JwtLoginSettings, http: httpx.AsyncClient):
        self.issuer = issuer
        self.settings = settings
        self.name = issuer.name
        self.label = settings.label
        self._http = http

    async def sign_in(self, identifier: str, password: str) -> Bearer:
        """Who the issuer says signed in, its token checked."""
        settings = self.settings
        try:
            response = await self._post(identifier, password)
        except httpx.HTTPError as error:
            raise LoginUnavailableError(f"{settings.url}: {type(error).__name__} {error}") from None
        status = response.status_code
        if status == httpx.codes.TOO_MANY_REQUESTS:
            raise IssuerThrottledError(_retry_after(response))
        if status in (400, 401, 403):  # the password grant answers 400 invalid_grant
            raise CredentialsRefusedError(f"HTTP {status}")
        if status != httpx.codes.OK:
            raise LoginUnavailableError(f"{settings.url}: HTTP {status}")
        token = _json(response).get(settings.token_field)
        if not isinstance(token, str):
            raise LoginUnavailableError(
                f"{settings.url}: no {settings.token_field!r} in the answer"
            )
        try:
            return await self.issuer.verify(token)
        except IssuerUnavailableError as error:
            raise LoginUnavailableError(str(error)) from None
        except TokenRejectedError as error:  # a misconfiguration, not the person's fault
            raise LoginUnavailableError(f"the token it gave is not valid here: {error}") from None

    async def _post(self, identifier: str, password: str) -> httpx.Response:
        settings = self.settings
        headers = {"Accept": "application/json"}
        if settings.format == "json":
            body = {settings.username_field: identifier, settings.password_field: password}
            return await self._http.post(settings.url, json=body, headers=headers)
        form = {"grant_type": "password", "username": identifier, "password": password}
        if settings.scope:
            form["scope"] = settings.scope
        auth: httpx.BasicAuth | None = None
        if settings.client_id is not None and settings.client_secret is not None:
            # RFC 6749 §2.3.1: form-encoded, then Basic.
            secret = settings.client_secret.get_secret_value()
            auth = httpx.BasicAuth(quote(settings.client_id, safe=""), quote(secret, safe=""))
        elif settings.client_id is not None:
            form["client_id"] = settings.client_id
        return await self._http.post(
            settings.url, data=form, auth=auth or httpx.USE_CLIENT_DEFAULT, headers=headers
        )


def _retry_after(response: httpx.Response) -> timedelta:
    value = response.headers.get("retry-after", "")
    return timedelta(seconds=int(value)) if value.isdigit() else RETRY_AFTER


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
