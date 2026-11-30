"""Placing and moving entities by hand, in a view (ADR-0017), and running the actions
their widgets offer (ADR-0025).

Everything happens under the view: it decides which entities the caller can
reach. The caller needs `entities:move` (or `entities:operate`, for actions) on
the view, or write access to it for cards (ADR-0038); share links never can
(their visitors have no session). Changes carry the entity's revision as
`If-Match` (412 when someone else changed it).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Header, Query, Response, status

from floormesh.api.deps import ActionsDep, MessagesDep, MovesDep, OeeDep, UserDep, csrf_protect
from floormesh.connectors.vda5050 import VdaOrder
from floormesh.core.events import EntityMessage
from floormesh.core.types import UtcDatetime
from floormesh.live.actions import ActionOutcome, ActionRun
from floormesh.live.messages import MessageJournal, MessagePost
from floormesh.live.moves import EntityChange, EntityCreate, EntityMove, EntityRack, PlacedEntity
from floormesh.oee.service import ReasonGiven, StopInfo, StopJournal
from floormesh.views.errors import InvalidError

router = APIRouter(
    prefix="/api/views/{view}/entities",
    tags=["entities"],
    dependencies=[Depends(csrf_protect)],
)

IfMatch = Annotated[
    str | None,
    Header(description="The entity's revision: refuse the change (412) if it changed since"),
]


def _revision(if_match: str | None) -> int | None:
    if if_match is None:
        return None
    value = if_match.strip().removeprefix("W/").strip('"')
    if not value.isdigit():
        raise InvalidError("If-Match must be the entity's revision number")
    return int(value)


def _tagged(response: Response, placed: PlacedEntity) -> PlacedEntity:
    response.headers["ETag"] = f'"{placed.revision}"'
    return placed


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_entity(
    view: str,
    body: Annotated[EntityCreate, Body()],
    response: Response,
    moves: MovesDep,
    principal: UserDep,
) -> PlacedEntity:
    """Add an entity of a widget that allows it (`interaction.create`), where it is dropped."""
    return _tagged(response, await moves.create(principal, view, body))


@router.post("/{entity_id}/position")
async def move_entity(
    view: str,
    entity_id: str,
    body: Annotated[EntityMove, Body()],
    response: Response,
    moves: MovesDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> PlacedEntity:
    """Put an entity the view shows somewhere else; the server applies the constraints."""
    placed = await moves.move(principal, view, entity_id, body, if_match=_revision(if_match))
    return _tagged(response, placed)


@router.post("/{entity_id}/slot")
async def rack_entity(
    view: str,
    entity_id: str,
    body: Annotated[EntityRack, Body()],
    response: Response,
    moves: MovesDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> PlacedEntity:
    """Put a device in a unit of a cabinet the view shows (`entities:move`): the same
    cabinet or another; refused when it does not fit or another device is there."""
    placed = await moves.rack(principal, view, entity_id, body, if_match=_revision(if_match))
    return _tagged(response, placed)


@router.patch("/{entity_id}")
async def change_entity(
    view: str,
    entity_id: str,
    body: Annotated[EntityChange, Body()],
    response: Response,
    moves: MovesDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> PlacedEntity:
    """Change a manual entity's status, declared attributes, or lock it."""
    placed = await moves.change(principal, view, entity_id, body, if_match=_revision(if_match))
    return _tagged(response, placed)


@router.delete("/{entity_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_entity(
    view: str,
    entity_id: str,
    moves: MovesDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> None:
    """Remove an entity people created."""
    await moves.delete(principal, view, entity_id, if_match=_revision(if_match))


@router.post("/{entity_id}/messages", status_code=status.HTTP_201_CREATED)
async def post_message(
    view: str,
    entity_id: str,
    body: Annotated[MessagePost, Body()],
    messages: MessagesDep,
    principal: UserDep,
) -> EntityMessage:
    """Say something about an entity the view shows (`entities:operate`): it goes into
    its journal, and alarm rules on `entity.message` see it."""
    return await messages.post(principal, view, entity_id, body)


@router.get("/{entity_id}/messages")
async def message_journal(
    view: str,
    entity_id: str,
    messages: MessagesDep,
    principal: UserDep,
    limit: Annotated[int, Query(ge=1, le=1000)] = 50,
    before: UtcDatetime | None = None,
) -> MessageJournal:
    """The entity's messages, newest first; `before` the oldest one for older ones."""
    return await messages.journal(principal, view, entity_id, limit=limit, before=before)


@router.get("/{entity_id}/stops")
async def stop_journal(
    view: str,
    entity_id: str,
    oee: OeeDep,
    principal: UserDep,
    since: UtcDatetime | None = None,
) -> StopJournal:
    """The entity's stops (its widget has `oee`, ADR-0055), the latest first: of the last
    day, or `since`; with the reasons its widget lists."""
    return await oee.stops(principal, view, entity_id, since)


@router.put("/{entity_id}/stops/{stop_id}")
async def give_reason(
    view: str,
    entity_id: str,
    stop_id: uuid.UUID,
    body: Annotated[ReasonGiven, Body()],
    oee: OeeDep,
    principal: UserDep,
) -> StopInfo:
    """Give a stop its reason (`entities:operate`): its time moves to it, hour by hour."""
    return await oee.give_reason(principal, view, entity_id, stop_id, body)


@router.post("/{entity_id}/actions/{action}")
async def run_action(
    view: str,
    entity_id: str,
    action: str,
    actions: ActionsDep,
    principal: UserDep,
    body: Annotated[ActionRun | None, Body()] = None,
) -> ActionOutcome:
    """Run one of the actions the entity's widget offers now (`entities:operate`, ADR-0025):
    set attributes, or send its device a command; audited."""
    return await actions.run(principal, view, entity_id, action, body or ActionRun())


@router.post("/{entity_id}/vda5050/order")
async def send_order(
    view: str,
    entity_id: str,
    order: Annotated[VdaOrder, Body()],
    actions: ActionsDep,
    principal: UserDep,
) -> ActionOutcome:
    """Send a VDA 5050 vehicle an order (ADR-0047): checked (nodes and edges joined by
    their `sequenceId`), sent by its connector if the instance allows commands
    (`commands: true`); `entities:operate`, audited."""
    return await actions.send(
        principal, view, entity_id, "order", {"order": order.model_dump(mode="json")}
    )
