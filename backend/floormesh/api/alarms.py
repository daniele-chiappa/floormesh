"""Alarms (ADR-0027): a view's alarms and what people do with them, and the rules.

A view's alarms are those of what it shows. Acknowledging, commenting and
assigning need `alarms:ack` on the view, shelving `alarms:shelve`; share links
never can. Rules are documents (JSON, or YAML with `Content-Type:
application/yaml`), read by anyone signed in and written with `alarms:manage`;
changes carry the rule's revision as `If-Match` (412 when someone else changed
it).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Header, Request, Response, status

from floormesh.alarms.lifecycle import (
    Acknowledge,
    AlarmDetail,
    AlarmRuleCheck,
    Assign,
    Comment,
    Shelve,
    Unshelve,
    ViewAlarms,
    parse_rule,
    rule_to_yaml,
)
from floormesh.alarms.models import AlarmOccurrence, AlarmRuleInfo
from floormesh.api.deps import AlarmsDep, UserDep, csrf_protect
from floormesh.api.documents import read_document
from floormesh.views.errors import InvalidError

router = APIRouter(tags=["alarms"], dependencies=[Depends(csrf_protect)])

IfMatch = Annotated[
    str | None,
    Header(description="The rule's revision: refuse the change (412) if it changed since"),
]


def _revision(if_match: str | None) -> int | None:
    if if_match is None:
        return None
    value = if_match.strip().removeprefix("W/").strip('"')
    if not value.isdigit():
        raise InvalidError("If-Match must be the rule's revision number")
    return int(value)


# --- a view's alarms -------------------------------------------------------------------------


@router.get("/api/views/{view}/alarms")
async def view_alarms(view: str, alarms: AlarmsDep, principal: UserDep) -> ViewAlarms:
    """The open alarms the view shows, most pressing first."""
    return await alarms.alarms(principal, view)


@router.get("/api/views/{view}/alarms/{alarm}")
async def view_alarm(
    view: str, alarm: uuid.UUID, alarms: AlarmsDep, principal: UserDep
) -> AlarmDetail:
    """An alarm the view shows, open or closed, with its journal."""
    return await alarms.detail(principal, view, alarm)


@router.post("/api/views/{view}/alarms/{alarm}/acknowledge")
async def acknowledge_alarm(
    view: str,
    alarm: uuid.UUID,
    alarms: AlarmsDep,
    principal: UserDep,
    body: Annotated[Acknowledge | None, Body()] = None,
) -> AlarmOccurrence:
    """Take it in charge, with a note (`alarms:ack`); a returned alarm closes."""
    return await alarms.acknowledge(principal, view, alarm, body or Acknowledge())


@router.post("/api/views/{view}/alarms/{alarm}/shelve")
async def shelve_alarm(
    view: str,
    alarm: uuid.UUID,
    body: Annotated[Shelve, Body()],
    alarms: AlarmsDep,
    principal: UserDep,
) -> AlarmOccurrence:
    """Silence it for a while, at most a day (`alarms:shelve`)."""
    return await alarms.shelve(principal, view, alarm, body)


@router.post("/api/views/{view}/alarms/{alarm}/unshelve")
async def unshelve_alarm(
    view: str,
    alarm: uuid.UUID,
    alarms: AlarmsDep,
    principal: UserDep,
    body: Annotated[Unshelve | None, Body()] = None,
) -> AlarmOccurrence:
    return await alarms.unshelve(principal, view, alarm, body or Unshelve())


@router.post("/api/views/{view}/alarms/{alarm}/silence")
async def silence_alarm(
    view: str,
    alarm: uuid.UUID,
    alarms: AlarmsDep,
    principal: UserDep,
    body: Annotated[Unshelve | None, Body()] = None,
) -> AlarmOccurrence:
    """Silence its sirens without taking it in charge (`alarms:ack`)."""
    return await alarms.silence(principal, view, alarm, body or Unshelve())


@router.post("/api/views/{view}/alarms/{alarm}/assign")
async def assign_alarm(
    view: str,
    alarm: uuid.UUID,
    body: Annotated[Assign, Body()],
    alarms: AlarmsDep,
    principal: UserDep,
) -> AlarmOccurrence:
    """Give it to someone to take care of, or to nobody (`alarms:ack`)."""
    return await alarms.assign(principal, view, alarm, body)


@router.post("/api/views/{view}/alarms/{alarm}/comments", status_code=status.HTTP_201_CREATED)
async def comment_alarm(
    view: str,
    alarm: uuid.UUID,
    body: Annotated[Comment, Body()],
    alarms: AlarmsDep,
    principal: UserDep,
) -> AlarmDetail:
    """A note in its journal (`alarms:ack`)."""
    return await alarms.comment(principal, view, alarm, body)


# --- rules -----------------------------------------------------------------------------------


def _tagged(response: Response, rule: AlarmRuleInfo) -> AlarmRuleInfo:
    response.headers["ETag"] = f'"{rule.revision}"'
    return rule


@router.get("/api/alarm-rules")
async def list_rules(alarms: AlarmsDep, principal: UserDep) -> list[AlarmRuleInfo]:
    return await alarms.rules(principal)


@router.post("/api/alarm-rules", status_code=status.HTTP_201_CREATED)
async def create_rule(
    request: Request, response: Response, alarms: AlarmsDep, principal: UserDep
) -> AlarmRuleInfo:
    """A rule from its definition (`alarms:manage`)."""
    spec = parse_rule(await read_document(request))
    return _tagged(response, await alarms.create_rule(principal, spec))


@router.post("/api/alarm-rules/check")
async def check_rule(request: Request, alarms: AlarmsDep, principal: UserDep) -> AlarmRuleCheck:
    """Validate a definition as saving it would, without saving it."""
    try:
        await alarms.check_rule(principal, parse_rule(await read_document(request)))
    except InvalidError as error:
        return AlarmRuleCheck(valid=False, problems=tuple(str(error).split("\n")))
    return AlarmRuleCheck(valid=True, problems=())


@router.get("/api/alarm-rules/{rule}")
async def get_rule(
    rule: str, response: Response, alarms: AlarmsDep, principal: UserDep
) -> AlarmRuleInfo:
    return _tagged(response, await alarms.rule(principal, rule))


@router.get("/api/alarm-rules/{rule}/yaml")
async def export_rule(rule: str, alarms: AlarmsDep, principal: UserDep) -> Response:
    info = await alarms.rule(principal, rule)
    return Response(rule_to_yaml(info.spec), media_type="application/yaml")


@router.put("/api/alarm-rules/{rule}")
async def update_rule(
    rule: str,
    request: Request,
    response: Response,
    alarms: AlarmsDep,
    principal: UserDep,
    if_match: IfMatch = None,
) -> AlarmRuleInfo:
    spec = parse_rule(await read_document(request))
    updated = await alarms.update_rule(principal, rule, spec, revision=_revision(if_match))
    return _tagged(response, updated)


@router.delete("/api/alarm-rules/{rule}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(rule: str, alarms: AlarmsDep, principal: UserDep) -> None:
    """Delete a rule: its open alarms close (out of service)."""
    await alarms.delete_rule(principal, rule)
