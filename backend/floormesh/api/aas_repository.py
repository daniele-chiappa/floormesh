"""The AAS API v3's read-only routes (IDTA-01002; ADR-0049) over an `AasSource`.

`repository_router` serves `floormesh.aas.repository.AasApi` for the source a
dependency gives each request: FloorMesh's own shells per view, or the emulator's.
A submodel's routes are served twice: under `/submodels/{id}`, and under
`/shells/{id}/submodels/{id}` for the submodels a shell refers to. Errors on these
routes are the specification's `Result`, a request that cannot be answered a 400
(`install` puts the handlers on an app, for the paths it is told).
"""

import json
import re
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Final, Literal

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException

from floormesh.aas.repository import (
    PROFILES,
    AasApi,
    AasError,
    AasSource,
    Json,
    result,
    shell_reference,
    submodel_as,
)

type Limit = Annotated[int | None, Query(ge=1)]
type Cursor = Annotated[str | None, Query()]
type IdShort = Annotated[str | None, Query(alias="idShort")]
type AssetIds = Annotated[str | None, Query(alias="assetIds")]
type SemanticId = Annotated[str | None, Query(alias="semanticId")]
type Level = Annotated[Literal["deep", "core"] | None, Query()]
type Extent = Annotated[Literal["withBlobValue", "withoutBlobValue"] | None, Query()]

MODIFIERS: Final = ("$metadata", "$value", "$reference", "$path")


def repository_router(source: Callable[..., Awaitable[AasSource]]) -> APIRouter:
    """The routes, over the `AasSource` the dependency `source` gives for a request."""
    router = APIRouter()

    async def api(found: Annotated[AasSource, Depends(source)]) -> AasApi:
        return AasApi(found)

    Api = Annotated[AasApi, Depends(api)]  # noqa: N806 (a type)

    @router.get("/description")
    async def description() -> Json:
        return {"profiles": list(PROFILES)}

    @router.get("/serialization")
    async def serialization(
        aas: Api,
        aas_ids: Annotated[list[str] | None, Query(alias="aasIds")] = None,
        submodel_ids: Annotated[list[str] | None, Query(alias="submodelIds")] = None,
        include_concept_descriptions: Annotated[
            bool, Query(alias="includeConceptDescriptions")
        ] = True,
    ) -> Json:
        return await aas.serialization(aas_ids or [], submodel_ids or [])

    # --- shells

    @router.get("/shells")
    async def shells(
        aas: Api,
        limit: Limit = None,
        cursor: Cursor = None,
        id_short: IdShort = None,
        asset_ids: AssetIds = None,
    ) -> Json:
        return await aas.shells(limit, cursor, id_short, asset_ids)

    @router.get("/shells/$reference")
    async def shell_references(
        aas: Api,
        limit: Limit = None,
        cursor: Cursor = None,
        id_short: IdShort = None,
        asset_ids: AssetIds = None,
    ) -> Json:
        return await aas.shell_references(limit, cursor, id_short, asset_ids)

    @router.get("/shells/{shell}")
    async def shell(aas: Api, shell: str) -> Json:
        return await aas.shell(shell)

    @router.get("/shells/{shell}/$reference")
    async def shell_reference_of(aas: Api, shell: str) -> Json:
        return shell_reference(await aas.shell(shell))

    @router.get("/shells/{shell}/asset-information")
    async def asset_information(aas: Api, shell: str) -> Json:
        return await aas.asset_information(shell)

    @router.get("/shells/{shell}/asset-information/thumbnail")
    async def thumbnail(aas: Api, shell: str) -> Response:
        await aas.shell(shell)
        raise AasError(404, "the shell has no thumbnail")

    @router.get("/shells/{shell}/submodel-refs")
    async def submodel_refs(
        aas: Api, shell: str, limit: Limit = None, cursor: Cursor = None
    ) -> Json:
        return await aas.submodel_refs(shell, limit, cursor)

    # --- submodels

    for modifier in ("", *MODIFIERS):
        router.add_api_route(
            f"/submodels{'/' + modifier if modifier else ''}",
            _all_submodels(Api, modifier),
            methods=["GET"],
            operation_id=f"get_all_submodels{modifier.replace('$', '_')}",
        )

    async def direct(aas: Api, submodel: str) -> Json:
        return await aas.submodel(submodel)

    async def through(aas: Api, shell: str, submodel: str) -> Json:
        return await aas.shell_submodel(shell, submodel)

    _submodel_routes(router, "/submodels/{submodel}", "submodel", Api, direct)
    _submodel_routes(router, "/shells/{shell}/submodels/{submodel}", "shell_submodel", Api, through)
    return router


def _all_submodels(api: Any, modifier: str) -> Callable[..., Awaitable[Json]]:
    async def all_submodels(
        aas: api,
        limit: Limit = None,
        cursor: Cursor = None,
        id_short: IdShort = None,
        semantic_id: SemanticId = None,
        level: Level = None,
        extent: Extent = None,
    ) -> Json:
        return await aas.submodels(  # type: ignore[no-any-return]
            limit, cursor, id_short, semantic_id, level, extent, modifier
        )

    return all_submodels


def _submodel_routes(
    router: APIRouter,
    base: str,
    name: str,
    api: Any,
    resolve: Callable[..., Awaitable[Json]],
) -> None:
    """One submodel's routes under `base`, the submodel found by `resolve`."""
    Submodel = Annotated[Json, Depends(resolve)]  # noqa: N806 (a type)

    def add(path: str, endpoint: Callable[..., Awaitable[Any]], operation: str) -> None:
        router.add_api_route(
            f"{base}{path}", endpoint, methods=["GET"], operation_id=f"{name}_{operation}"
        )

    for modifier in (None, *MODIFIERS):

        def one(modifier: str | None = modifier) -> Callable[..., Awaitable[Any]]:
            async def submodel(found: Submodel, level: Level = None, extent: Extent = None) -> Any:
                return submodel_as(found, modifier, level, extent)

            return submodel

        add(f"/{modifier}" if modifier else "", one(), _operation("get", modifier))

    for modifier in (None, *MODIFIERS):

        def listed(modifier: str | None = modifier) -> Callable[..., Awaitable[Any]]:
            async def elements(
                aas: api,
                found: Submodel,
                limit: Limit = None,
                cursor: Cursor = None,
                level: Level = None,
                extent: Extent = None,
            ) -> Json:
                return await aas.elements(  # type: ignore[no-any-return]
                    found, limit, cursor, level, extent, modifier
                )

            return elements

        add(
            f"/submodel-elements{'/' + modifier if modifier else ''}",
            listed(),
            _operation("elements", modifier),
        )

    for modifier in (None, *MODIFIERS):

        def single(modifier: str | None = modifier) -> Callable[..., Awaitable[Any]]:
            async def element(
                aas: api,
                found: Submodel,
                path: str,
                level: Level = None,
                extent: Extent = None,
            ) -> Any:
                return await aas.element(found, path, modifier, level, extent)

            return element

        add(
            f"/submodel-elements/{{path}}{'/' + modifier if modifier else ''}",
            single(),
            _operation("element", modifier),
        )

    async def attachment(aas: api, found: Submodel, path: str) -> Response:
        data, content_type, file_name = await aas.attachment(found, path)
        return Response(
            data,
            media_type=content_type,
            headers={
                "Content-Disposition": f'attachment; filename="{file_name}"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    add("/submodel-elements/{path}/attachment", attachment, "attachment")


def _operation(kind: str, modifier: str | None) -> str:
    return f"{kind}{'_' + modifier.lstrip('$') if modifier else ''}"


def _text(response: Response) -> str:
    try:
        detail = json.loads(bytes(response.body)).get("detail")
    except (ValueError, AttributeError):
        return "the request cannot be answered"
    if isinstance(detail, list) and detail and isinstance(detail[0], dict):
        where = ".".join(str(p) for p in detail[0].get("loc", ()))
        return f"{where}: {detail[0].get('msg')}"
    return str(detail) if detail else "the request cannot be answered"


def install(
    app: FastAPI, paths: re.Pattern[str] | None = None, also: tuple[type[Exception], ...] = ()
) -> None:
    """Errors on the AAS routes (all of the app's, or those `paths` matches) answered as
    the specification's `Result`: those the routes raise, unknown routes, parameters it
    cannot read (400, where FastAPI would say 422) and the app's own errors (`also`),
    with the status the app's handlers give them."""

    async def aas_error(request: Request, error: Exception) -> Response:
        if not isinstance(error, AasError):
            raise error
        return JSONResponse(result(error.status, error.text), status_code=error.status)

    app.add_exception_handler(AasError, aas_error)
    defaults: dict[type[Exception], Callable[[Request, Any], Any]] = {
        RequestValidationError: request_validation_exception_handler,
        HTTPException: http_exception_handler,
    }
    for kind in (*defaults, *also):
        before = app.exception_handlers.get(kind, defaults.get(kind))
        if before is None:
            continue

        async def handler(
            request: Request,
            error: Exception,
            before: Callable[[Request, Any], Any] = before,
        ) -> Response:
            response: Response = await before(request, error)
            if paths is not None and not paths.match(request.url.path):
                return response
            status = 400 if response.status_code == 422 else response.status_code
            return JSONResponse(result(status, _text(response)), status_code=status)

        app.add_exception_handler(kind, handler)


def standalone_app(source: AasSource, prefix: str) -> FastAPI:
    """An AAS repository of its own (the emulator), at `prefix`."""

    async def given() -> AasSource:
        return source

    app = FastAPI(title="AAS repository", openapi_url=None, docs_url=None, redoc_url=None)
    app.include_router(repository_router(given), prefix=prefix)
    install(app)
    return app
