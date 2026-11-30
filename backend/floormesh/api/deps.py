"""Request dependencies: runtime, authentication, authorization, CSRF protection."""

from collections.abc import Mapping
from typing import Annotated, Final

from fastapi import Depends, HTTPException, Request, status

from floormesh.alarms.lifecycle import AlarmService
from floormesh.auth.access import Principal
from floormesh.auth.issuers import looks_like_jwt
from floormesh.auth.service import AuthService
from floormesh.live.actions import ActionService
from floormesh.live.cables import CableService
from floormesh.live.messages import MessageService
from floormesh.live.moves import MoveService
from floormesh.oee.service import OeeService
from floormesh.runtime import Runtime
from floormesh.views.maps import MapService
from floormesh.views.shares import ShareService
from floormesh.views.views import ViewService
from floormesh.views.widgets import WidgetService

SESSION_COOKIE: Final = "floormesh_session"
CSRF_HEADER: Final = "X-FloorMesh-Request"
"""Custom header required on state-changing requests. Browsers cannot send it
cross-site without a CORS preflight, which the API approves for the trusted origins
only (`FLOORMESH_ALLOWED_ORIGINS`, ADR-0035)."""

_SAFE_METHODS: Final = frozenset({"GET", "HEAD", "OPTIONS"})


def get_runtime(request: Request) -> Runtime:
    runtime: Runtime = request.app.state.runtime
    return runtime


RuntimeDep = Annotated[Runtime, Depends(get_runtime)]


def get_auth(runtime: RuntimeDep) -> AuthService:
    if runtime.auth is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "sign-in needs a database")
    return runtime.auth


AuthDep = Annotated[AuthService, Depends(get_auth)]


def session_cookie(cookies: Mapping[str, str]) -> str | None:
    """The session cookie's token. Never a JWT (ADR 0034): those count only as bearers,
    so that a sibling sub-domain, which may set cookies for the parent domain, cannot
    plant one."""
    token = cookies.get(SESSION_COOKIE)
    return None if token is None or looks_like_jwt(token) else token


def session_token(request: Request) -> str | None:
    return session_cookie(request.cookies)


def bearer_token(headers: Mapping[str, str]) -> str | None:
    """A token from `Authorization: Bearer ...`: an API token (ADR 0031) or an external
    issuer's JWT (ADR 0034)."""
    scheme, _, value = headers.get("authorization", "").partition(" ")
    return (value.strip() or None) if scheme.lower() == "bearer" else None


def credential(request: Request) -> str | None:
    """Who the request says it is: a bearer token, else the session cookie."""
    return bearer_token(request.headers) or session_token(request)


MUST_CHOOSE: Final = "choose a new password first (POST /api/auth/password)"


async def optional_principal(request: Request, auth: AuthDep) -> Principal | None:
    token = credential(request)
    principal = await auth.principal(token)
    if principal is None and token and await auth.principal(token, pending=True) is not None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, MUST_CHOOSE)
    request.state.principal = principal
    return principal


async def account_principal(request: Request, auth: AuthDep) -> Principal:
    """The session's user, one who must choose a new password too: for their account's
    own endpoints only (who they are, the new password)."""
    principal = await auth.principal(credential(request), pending=True)
    if principal is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")
    return principal


AccountDep = Annotated[Principal, Depends(account_principal)]


async def require_user(
    principal: Annotated[Principal | None, Depends(optional_principal)],
) -> Principal:
    if principal is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")
    return principal


UserDep = Annotated[Principal, Depends(require_user)]


async def require_admin(principal: UserDep) -> Principal:
    if not principal.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "administrators only")
    return principal


AdminDep = Annotated[Principal, Depends(require_admin)]


async def csrf_protect(request: Request) -> None:
    # A bearer token is no ambient credential: a page elsewhere cannot send one.
    if bearer_token(request.headers) is not None:
        return
    if request.method not in _SAFE_METHODS and CSRF_HEADER.lower() not in request.headers:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"missing {CSRF_HEADER} header")


def _needs_database() -> HTTPException:
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "maps and views need a database")


def get_maps(runtime: RuntimeDep) -> MapService:
    if runtime.maps is None:
        raise _needs_database()
    return runtime.maps


def get_views(runtime: RuntimeDep) -> ViewService:
    if runtime.views is None:
        raise _needs_database()
    return runtime.views


def get_shares(runtime: RuntimeDep) -> ShareService:
    if runtime.shares is None:
        raise _needs_database()
    return runtime.shares


MapsDep = Annotated[MapService, Depends(get_maps)]
ViewsDep = Annotated[ViewService, Depends(get_views)]
SharesDep = Annotated[ShareService, Depends(get_shares)]


def get_moves(runtime: RuntimeDep) -> MoveService:
    if runtime.moves is None:
        raise _needs_database()
    return runtime.moves


MovesDep = Annotated[MoveService, Depends(get_moves)]


def get_actions(runtime: RuntimeDep) -> ActionService:
    if runtime.actions is None:
        raise _needs_database()
    return runtime.actions


ActionsDep = Annotated[ActionService, Depends(get_actions)]


def get_messages(runtime: RuntimeDep) -> MessageService:
    if runtime.messages is None:
        raise _needs_database()
    return runtime.messages


MessagesDep = Annotated[MessageService, Depends(get_messages)]


def get_oee(runtime: RuntimeDep) -> OeeService:
    if runtime.oee_service is None:
        raise _needs_database()
    return runtime.oee_service


OeeDep = Annotated[OeeService, Depends(get_oee)]


def get_alarms(runtime: RuntimeDep) -> AlarmService:
    if runtime.alarm_service is None:
        raise _needs_database()
    return runtime.alarm_service


AlarmsDep = Annotated[AlarmService, Depends(get_alarms)]


def get_cables(runtime: RuntimeDep) -> CableService:
    if runtime.cables is None:
        raise _needs_database()
    return runtime.cables


CablesDep = Annotated[CableService, Depends(get_cables)]


def get_widget_studio(runtime: RuntimeDep) -> WidgetService:
    if runtime.widget_studio is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "widgets need a database")
    return runtime.widget_studio


StudioDep = Annotated[WidgetService, Depends(get_widget_studio)]
