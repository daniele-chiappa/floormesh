"""Sign-in, sign-out and the current user."""

import secrets
from typing import Annotated, Final
from urllib.parse import urlencode

import structlog
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from floormesh.api.deps import (
    SESSION_COOKIE,
    AccountDep,
    AuthDep,
    RuntimeDep,
    bearer_token,
    credential,
    csrf_protect,
    session_token,
)
from floormesh.auth.delegated import LoginUnavailableError
from floormesh.auth.directory import DirectoryError
from floormesh.auth.issuers import IssuerUnavailableError, TokenRejectedError, looks_like_jwt
from floormesh.auth.models import (
    AuthConfig,
    CurrentUser,
    LocaleChoice,
    LoginRequest,
    PasswordChange,
    SessionInfo,
    TokenSessionInfo,
)
from floormesh.auth.oidc import SIGN_IN_TTL
from floormesh.auth.passwords import WeakPasswordError
from floormesh.auth.service import (
    LoginRejectedError,
    SignInFailedError,
    SignInFailure,
    current_user,
)
from floormesh.auth.throttle import LoginThrottledError
from floormesh.core.types import utc_now
from floormesh.runtime import Runtime

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"], dependencies=[Depends(csrf_protect)])

SIGN_IN_COOKIE: Final = "floormesh_sign_in"
"""The state of the sign-in this browser started at an identity provider (ADR 0030)."""

SIGN_IN_PATH: Final = "/api/auth/oidc/"


def _set_session_cookie(
    response: Response, runtime: RuntimeDep, token: str, *, max_age: int | None = None
) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age or int(runtime.settings.session_max_age.total_seconds()),
        httponly=True,
        secure=runtime.settings.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.get("/config")
async def auth_config(auth: AuthDep, runtime: RuntimeDep) -> AuthConfig:
    return auth.config().model_copy(update={"trusted_origins": runtime.settings.trusted_origins})


@router.post("/login")
async def login(
    body: Annotated[LoginRequest, Body()],
    request: Request,
    response: Response,
    auth: AuthDep,
    runtime: RuntimeDep,
) -> CurrentUser:
    try:
        result = await auth.login(
            body.identifier,
            body.password,
            client=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
    except LoginThrottledError as error:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            str(error),
            headers={"Retry-After": str(int(error.retry_after.total_seconds()) + 1)},
        ) from None
    except LoginRejectedError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials") from None
    except LoginUnavailableError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "the sign-in service cannot be reached right now; try again later",
        ) from None
    _set_session_cookie(response, runtime, result.token)
    return _with_runtime(result.user, runtime)


@router.post("/token-exchange")
async def token_exchange(
    request: Request, response: Response, auth: AuthDep, runtime: RuntimeDep
) -> TokenSessionInfo:
    """A session for the bearer of an external issuer's JWT, bound to it (ADR 0034): it
    ends a few minutes after the token, unless a newer token is exchanged before. The
    browser's session of the same person is renewed: the same cookie, lasting longer."""
    token = bearer_token(request.headers)
    if token is None or not looks_like_jwt(token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "send the token as a bearer")
    try:
        session = await auth.exchange(
            token, current=session_token(request), user_agent=request.headers.get("user-agent")
        )
    except IssuerUnavailableError as error:
        log.warning("token exchange: the issuer is unavailable", error=str(error))
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "the issuer is unavailable"
        ) from None
    except TokenRejectedError as error:
        log.info("token exchange refused", reason=str(error))
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token refused") from None
    # Renewed too: the cookie, the same one, must last as long as the session now does.
    remaining = (session.expires_at - utc_now()).total_seconds()
    _set_session_cookie(response, runtime, session.token, max_age=max(int(remaining), 1))
    return TokenSessionInfo(
        user=session.user, expires_at=session.expires_at, renewed=session.renewed
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, auth: AuthDep) -> None:
    if token := session_token(request):
        await auth.logout(token)
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.post("/refresh")
async def refresh(
    request: Request, response: Response, auth: AuthDep, runtime: RuntimeDep
) -> CurrentUser:
    """Rotate the session token, e.g. after a privilege change."""
    token = session_token(request)
    new_token = await auth.sessions.rotate(token) if token else None
    principal = await auth.principal(new_token, pending=True)
    if new_token is None or principal is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")
    _set_session_cookie(response, runtime, new_token)
    return _with_runtime(current_user(principal), runtime)


@router.get("/me")
async def me(principal: AccountDep, runtime: RuntimeDep) -> CurrentUser:
    return _with_runtime(current_user(principal), runtime)


@router.get("/session")
async def session(request: Request, auth: AuthDep, runtime: RuntimeDep) -> SessionInfo:
    """Who is signed in, `null` when no one is: what the web client asks when a page opens,
    so that a browser without a session logs no error (`/me` answers 401 then)."""
    principal = await auth.principal(credential(request), pending=True)
    if principal is None:
        return SessionInfo(user=None)
    return SessionInfo(user=_with_runtime(current_user(principal), runtime))


def _with_runtime(user: CurrentUser, runtime: Runtime) -> CurrentUser:
    """What the instance runs, that the person may use: the agent."""
    agent = runtime.agent is not None and runtime.agent.service is not None
    return user.model_copy(update={"agent": agent})


@router.put("/me/locale", status_code=status.HTTP_204_NO_CONTENT)
async def choose_locale(
    body: Annotated[LocaleChoice, Body()], principal: AccountDep, auth: AuthDep
) -> None:
    """The language you choose for the interface, on every device you sign in on
    (ADR-0074); `null` goes back to the browser's. Not for an agent acting for you."""
    if principal.agent_conversation is not None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only the person chooses their language")
    try:
        await auth.directory.set_locale(principal.user_id, body.locale)
    except DirectoryError as error:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(error)) from None


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: Annotated[PasswordChange, Body()], request: Request, principal: AccountDep, auth: AuthDep
) -> None:
    """Change your own password (the one step left when it must be changed); your other
    sessions are signed out."""
    try:
        await auth.change_own_password(
            principal,
            body.current_password,
            body.new_password,
            token=session_token(request) or "",
        )
    except LoginRejectedError:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "current password is wrong") from None
    except WeakPasswordError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None


# --- identity providers (OpenID Connect, ADR 0030) ------------------------------------


@router.get("/oidc/{provider}/start", response_class=RedirectResponse, status_code=302)
async def oidc_start(
    provider: str,
    request: Request,
    auth: AuthDep,
    runtime: RuntimeDep,
    next_path: Annotated[str, Query(alias="next")] = "/",
) -> Response:
    """Send the browser to the identity provider's sign-in page."""
    if provider not in auth.identity_providers:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no identity provider {provider!r}")
    target = local_path(next_path)
    try:
        url, state = await auth.begin_sign_in(
            provider, _redirect_uri(request, runtime, provider), target
        )
    except SignInFailedError as error:
        return _back_to_sign_in(error.reason, target)
    response = RedirectResponse(url, status.HTTP_302_FOUND)
    response.set_cookie(
        SIGN_IN_COOKIE,
        state,
        max_age=int(SIGN_IN_TTL.total_seconds()),
        httponly=True,
        secure=runtime.settings.cookie_secure,
        samesite="lax",
        path=SIGN_IN_PATH,
    )
    return response


@router.get(
    "/oidc/{provider}/callback",
    name="oidc_callback",
    response_class=RedirectResponse,
    status_code=302,
)
async def oidc_callback(
    provider: str,
    request: Request,
    auth: AuthDep,
    runtime: RuntimeDep,
    state: str = "",
    code: str | None = None,
    error: str | None = None,
) -> Response:
    """Where the identity provider sends the browser back: signed in, on to `next`."""
    sign_in = auth.sign_ins.take(state) if state else None
    bound = request.cookies.get(SIGN_IN_COOKIE, "")
    response: Response
    if sign_in is None or sign_in.provider != provider or not secrets.compare_digest(bound, state):
        # Expired, used, or started by another browser (a forged callback).
        log.info("sign-in callback refused", provider=provider, known=sign_in is not None)
        response = _back_to_sign_in("failed", "/")
    elif error is not None or not code:
        log.info("sign-in not completed at the provider", provider=provider, error=error)
        reason: SignInFailure = "cancelled" if error == "access_denied" else "failed"
        response = _back_to_sign_in(reason, sign_in.next)
    else:
        try:
            result = await auth.complete_sign_in(
                sign_in, code, user_agent=request.headers.get("user-agent")
            )
        except SignInFailedError as failure:
            response = _back_to_sign_in(failure.reason, sign_in.next)
        else:
            response = RedirectResponse(sign_in.next, status.HTTP_302_FOUND)
            _set_session_cookie(response, runtime, result.token)
    response.delete_cookie(SIGN_IN_COOKIE, path=SIGN_IN_PATH)
    return response


def local_path(value: str) -> str:
    """`value` when it is a path of this site, else `/`: never a way elsewhere."""
    # Browsers read a backslash as `/` and drop tabs and line ends, which would make
    # `/\x` or `/<tab>/x` the address of another site, `//x`.
    local = value.startswith("/") and not value.startswith("//")
    return value if local and "\\" not in value and value.isprintable() else "/"


def _redirect_uri(request: Request, runtime: RuntimeDep, provider: str) -> str:
    if public := runtime.settings.public_url:
        return f"{public}{SIGN_IN_PATH}{provider}/callback"
    return str(request.url_for("oidc_callback", provider=provider))


def _back_to_sign_in(reason: SignInFailure, next_path: str) -> RedirectResponse:
    query = {"sso_error": reason} | ({"next": next_path} if next_path != "/" else {})
    return RedirectResponse(f"/login?{urlencode(query)}", status.HTTP_302_FOUND)
