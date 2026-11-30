"""The agent in the map editor (ADR-0071) and in live views (ADR-0072): their WebSockets,
`/api/maps/{slug}/agent` and `/api/views/{slug}/agent` (contracts/agent-protocol.md), and
the person's conversations on the map or the view."""

from fastapi import APIRouter, HTTPException, WebSocket, status

from floormesh.agent.gateway import SubjectKind
from floormesh.agent.protocol import AgentStatus
from floormesh.api.deps import RuntimeDep, UserDep, session_cookie
from floormesh.api.ws import WebSocketTransport, origin_allowed
from floormesh.runtime import Runtime

router = APIRouter(prefix="/api/maps", tags=["maps"])
views_router = APIRouter(prefix="/api/views", tags=["views"])


@router.get("/{slug}/agent", response_model=AgentStatus)
async def agent_status(slug: str, runtime: RuntimeDep, principal: UserDep) -> AgentStatus:
    """Whether the agent is on, its limits, and your conversations on the map."""
    if runtime.agent is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "maps need the database")
    return await runtime.agent.status(principal, slug)


@views_router.get("/{slug}/agent", response_model=AgentStatus)
async def view_agent_status(slug: str, runtime: RuntimeDep, principal: UserDep) -> AgentStatus:
    """Whether the agent is on in the view, its limits, and your conversations there."""
    if runtime.agent is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "views need the database")
    return await runtime.agent.view_status(principal, slug)


@router.websocket("/{slug}/agent")
async def agent(websocket: WebSocket, slug: str) -> None:
    await _serve(websocket, slug, "map")


@views_router.websocket("/{slug}/agent")
async def view_agent(websocket: WebSocket, slug: str) -> None:
    await _serve(websocket, slug, "view")


async def _serve(websocket: WebSocket, slug: str, on: SubjectKind) -> None:
    runtime: Runtime = websocket.app.state.runtime
    await websocket.accept()
    transport = WebSocketTransport(websocket)
    if runtime.agent is None:
        await transport.close(4503, f"{on}s need the database")
        return
    headers = websocket.headers
    await runtime.agent.serve(
        transport,
        slug,
        # The session cookie only: a person's page (an API token's agent has /mcp).
        token=session_cookie(websocket.cookies),
        origin_allowed=origin_allowed(
            headers.get("origin"), headers.get("host"), runtime.settings.trusted_origins
        ),
        on=on,
    )
