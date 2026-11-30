"""ASGI application factory.

Run in development with::

    uv run uvicorn floormesh.api.app:create_app --factory --reload

and in production with `floormesh serve` (see `floormesh.cli`).
"""

import contextlib
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from floormesh import __version__, logs
from floormesh.api import (
    aas,
    aas_repository,
    agent,
    alarms,
    assignments,
    auth,
    connectors,
    entities,
    errors,
    evacuation,
    graphql,
    health,
    help,
    integrations,
    links,
    locations,
    mapping,
    maps,
    metrics,
    navigation,
    people,
    share,
    system,
    tokens,
    users,
    views,
    widgets,
    ws,
)
from floormesh.api.bodies import UnreadBodies
from floormesh.api.cors import TrustedOrigins
from floormesh.api.mcp.server import create_server, route, serving, transport
from floormesh.api.requests import RequestIds
from floormesh.api.security import SecurityHeaders
from floormesh.api.web import mount_web
from floormesh.runtime import Runtime
from floormesh.settings import Settings
from floormesh.views.errors import DomainError


def create_app(settings: Settings | None = None, runtime: Runtime | None = None) -> FastAPI:
    runtime = runtime or Runtime.from_settings(settings or Settings())
    logs.configure(runtime.settings.log_output, runtime.settings.log_level)
    # /mcp (ADR-0060)
    agents = transport(create_server(runtime)) if runtime.settings.mcp_enabled else None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            await runtime.start()
        except BaseException:
            # Let go of what did start (the database's connections first), then fail.
            with contextlib.suppress(Exception):
                await runtime.stop()
            raise
        try:
            async with serving(agents) if agents is not None else contextlib.nullcontext():
                yield
        finally:
            await runtime.stop()

    app = FastAPI(title="FloorMesh", version=__version__, lifespan=lifespan)
    app.state.runtime = runtime
    app.include_router(health.router)
    app.include_router(help.router)
    app.include_router(metrics.router)
    app.include_router(system.router)
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(tokens.router)
    app.include_router(connectors.router)
    app.include_router(integrations.router)
    app.include_router(people.router)
    app.include_router(assignments.router)
    app.include_router(maps.router)
    app.include_router(locations.router)
    app.include_router(mapping.router)
    app.include_router(views.router)
    app.include_router(entities.router)
    app.include_router(aas.router)
    app.include_router(aas.entity_router)
    app.include_router(aas.view_repository)
    app.include_router(alarms.router)
    app.include_router(navigation.router)
    app.include_router(evacuation.router)
    app.include_router(links.router)
    app.include_router(share.router)
    app.include_router(widgets.router)
    app.include_router(ws.router)
    app.include_router(agent.router)
    app.include_router(agent.views_router)
    app.include_router(graphql.router(ide=runtime.settings.graphql_ide), prefix="/graphql")
    if agents is not None:
        app.router.routes.append(route(runtime, agents))
    errors.register(app)
    # after the app's: the AAS routes' errors as the AAS API says (ADR-0049)
    aas_repository.install(app, re.compile(r"/api/views/[^/]+/aas/v3(/|$)"), (DomainError,))
    settings = runtime.settings
    if settings.web_dir is not None:  # last: after every route of the API
        mount_web(
            app,
            settings.web_dir,
            embed_origins=settings.embed_origins,
            trusted_origins=settings.allowed_origins,
        )
    https = bool(settings.public_url and settings.public_url.startswith("https://"))
    app.add_middleware(SecurityHeaders, hsts=settings.env == "production" and https)
    if settings.allowed_origins:
        app.add_middleware(TrustedOrigins, origins=settings.trusted_origins)
    # around every answer that may come before the body, the proxies' and TrustedOrigins' too
    app.add_middleware(UnreadBodies, limit=2 * settings.max_upload_mb * 1024 * 1024)
    app.add_middleware(RequestIds)  # the outermost: every line of a request has its id
    return app
