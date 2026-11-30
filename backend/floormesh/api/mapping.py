"""The map pipeline's building blocks, for editors: generators and trying layer rules."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends

from floormesh.api.deps import MapsDep, UserDep, csrf_protect
from floormesh.mapping.rules import (
    GeneratorInfo,
    RuleTest,
    RuleTestResult,
    generator_infos,
    try_rules,
)
from floormesh.views.navigation import (
    RouteTest,
    RouteTestResult,
    grid_of,
    info_of,
    route_of,
)

router = APIRouter(prefix="/api/mapping", tags=["maps"], dependencies=[Depends(csrf_protect)])


@router.get("/generators")
async def list_generators(maps: MapsDep, _: UserDep) -> list[GeneratorInfo]:
    """Generators layer rules can name, with the JSON Schema of their parameters."""
    return generator_infos(maps.pipeline.generators)


@router.post("/layer-rules/test")
async def try_layer_rules(
    body: Annotated[RuleTest, Body()], maps: MapsDep, _: UserDep
) -> RuleTestResult:
    """Which rule each layer matches, with what parameters, and what is wrong."""
    return try_rules(body.rules, body.layers, maps.pipeline.generators)


@router.post("/route")
async def try_route(body: Annotated[RouteTest, Body()], _: UserDep) -> RouteTestResult:
    """The walking route between two points of a floor scene, and its walkable area in
    short (ADR-0028): for the editor to try its draft before publishing it."""
    grid = await grid_of(body.scene)
    return RouteTestResult(route=route_of(grid, body.start, body.goal), navigation=info_of(grid))
