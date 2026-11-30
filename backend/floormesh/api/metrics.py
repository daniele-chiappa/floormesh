"""`GET /metrics` for Prometheus (DO1): behind a token of its own, or open on purpose."""

import secrets

from fastapi import APIRouter, HTTPException, Request, Response, status

from floormesh.api.deps import RuntimeDep, bearer_token
from floormesh.telemetry import CONTENT_TYPE

router = APIRouter(tags=["operations"])


@router.get("/metrics", response_class=Response)
async def metrics(request: Request, runtime: RuntimeDep) -> Response:
    settings = runtime.settings
    token = settings.metrics_token
    if token is not None:
        given = bearer_token(request.headers) or ""
        if not secrets.compare_digest(given.encode(), token.get_secret_value().encode()):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "metrics need Authorization: Bearer <FLOORMESH_METRICS_TOKEN>",
                headers={"WWW-Authenticate": "Bearer"},
            )
    elif not settings.metrics_public:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "set FLOORMESH_METRICS_TOKEN for /metrics")
    return Response(await runtime.telemetry.scrape(runtime), media_type=CONTENT_TYPE)
