"""A scripted session (ADR-0071): no model, the same protocol, FloorMesh's MCP tools called
for real with the conversation's delegated token. CI and the tests run it, so that the
editor's side is tested without spending anything.

The script is YAML. A turn with `when` plays for each message that holds its label; the
others play in order, one for each message no label picks. `{map}` in what a step says or
in its arguments is the conversation's map (the one its delegated token sees), and
`{view}` its view, in a live view (ADR-0072)::

    turns:
      - when: "[racks]"
        steps:
          - say: "First the hall's floor."
          - call: edit_features
            arguments: {map: "{map}", floor: B1, add: [{preset: floor, geometry: {...}}]}
          - pause: 0.5             # seconds
          - wait_for_stop: true    # until Stop, then the turn ends `stopped`
"""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import AsyncExitStack, suppress
from pathlib import Path
from typing import Any, Final, Literal

import httpx2
import yaml
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, ConfigDict, Field, PositiveFloat

from floormesh_agent.protocol import Event, Ready, Start, Text, Tool, ToolResult, TurnEnded
from floormesh_agent.summaries import PREFIX, summarize_call, summarize_result


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    say: str | None = None
    call: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    pause: PositiveFloat | None = None
    wait_for_stop: Literal[True] | None = None


class ScriptTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    when: str | None = Field(default=None, min_length=1)
    """A label: the turn plays for each message that holds it."""

    steps: tuple[Step, ...]


class Script(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    turns: tuple[ScriptTurn, ...]

    @classmethod
    def load(cls, path: Path) -> "Script":
        return cls.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


MAP: Final = "{map}"
VIEW: Final = "{view}"
_LISTS: Final = {MAP: ("list_maps", "maps"), VIEW: ("list_views", "views")}
"""What fills each placeholder: the tool listing them, and its list's key."""


def _fill(value: Any, slugs: Mapping[str, str]) -> Any:
    """`value` with `{map}` and `{view}` in its strings made the slugs."""
    if isinstance(value, str):
        for placeholder, slug in slugs.items():
            value = value.replace(placeholder, slug)
        return value
    if isinstance(value, list | tuple):
        return [_fill(item, slugs) for item in value]
    if isinstance(value, dict):
        return {key: _fill(item, slugs) for key, item in value.items()}
    return value


type CallTool = Callable[[str, Mapping[str, Any]], Awaitable[tuple[bool, Any]]]
"""Call one of FloorMesh's tools: whether it failed, and its content."""


class ScriptedSession:
    """A conversation that plays a script's turns, one for each message."""

    def __init__(
        self,
        start: Start,
        script: Script,
        *,
        tools: Callable[[], Awaitable[Sequence[str]]] | None = None,
        call: CallTool | None = None,
    ) -> None:
        self._start = start
        self._script = script
        self._played: set[int] = set()
        self._slugs: dict[str, str] = {}
        self._stop = asyncio.Event()
        self._exit = AsyncExitStack()
        self._client: Client | None = None
        self._tools = tools or self._list_tools
        self._call = call or self._call_tool

    async def open(self) -> Ready:
        names = tuple(f"{PREFIX}{name}" for name in await self._tools())
        session = self._start.resume or f"script-{self._start.conversation}"
        return Ready(session_id=session, tools=names, model="script")

    def _pick(self, text: str) -> ScriptTurn | None:
        """The turn for a message: the first whose label it holds, else the next unlabelled."""
        turns = self._script.turns
        labelled = next((t for t in turns if t.when is not None and t.when in text), None)
        if labelled is not None:
            return labelled
        for index, played in enumerate(turns):
            if played.when is None and index not in self._played:
                self._played.add(index)
                return played
        return None

    async def _slug(self, placeholder: str) -> str:
        """The conversation's map, or its view: the only one its token lists."""
        if placeholder not in self._slugs:
            tool, key = _LISTS[placeholder]
            failed, content = await self._call(tool, {})
            found = [] if failed or not content else json.loads(content[0]["text"])[key]
            if len(found) != 1:
                raise ValueError(f"the script's {placeholder}: the token lists {len(found)} {key}")
            self._slugs[placeholder] = str(found[0]["slug"])
        return self._slugs[placeholder]

    async def turn(self, turn: int, text: str) -> AsyncIterator[Event]:
        self._stop.clear()
        chosen = self._pick(text)
        if chosen is None:
            yield TurnEnded(turn=turn, status="error", message=f"the script has no turn {turn}")
            return
        written = chosen.model_dump_json()
        try:
            slugs = {p: await self._slug(p) for p in _LISTS if p in written}
        except ValueError as error:
            yield TurnEnded(turn=turn, status="error", message=str(error))
            return
        for index, scripted in enumerate(chosen.steps):
            step = Step.model_validate(_fill(scripted.model_dump(), slugs)) if slugs else scripted
            if self._stop.is_set():
                yield TurnEnded(turn=turn, status="stopped", cost_usd=0)
                return
            if step.say is not None:
                for word in step.say.split(" "):
                    yield Text(turn=turn, delta=word + " ")
            if step.call is not None:
                call = f"script-{turn}-{index}"
                yield Tool(
                    turn=turn, call=call, name=step.call, summary=summarize_call(step.arguments)
                )
                failed, content = await self._call(step.call, step.arguments)
                yield ToolResult(
                    turn=turn,
                    call=call,
                    ok=not failed,
                    summary=summarize_result(content, is_error=failed),
                )
            if step.pause is not None:
                with suppress(TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), step.pause)
            if step.wait_for_stop:
                await self._stop.wait()
        status = "stopped" if self._stop.is_set() else "done"
        yield TurnEnded(turn=turn, status=status, cost_usd=0)

    async def stop(self) -> None:
        self._stop.set()

    async def close(self) -> None:
        self._stop.set()
        await self._exit.aclose()
        self._client = None

    async def _mcp(self) -> Client:
        if self._client is None:
            http = await self._exit.enter_async_context(
                httpx2.AsyncClient(
                    headers={"Authorization": f"Bearer {self._start.mcp_token}"}, timeout=180
                )
            )
            self._client = await self._exit.enter_async_context(
                Client(streamable_http_client(self._start.mcp_url, http_client=http))
            )
        return self._client

    async def _list_tools(self) -> Sequence[str]:
        return [tool.name for tool in (await (await self._mcp()).list_tools()).tools]

    async def _call_tool(self, name: str, arguments: Mapping[str, Any]) -> tuple[bool, Any]:
        result = await (await self._mcp()).call_tool(name, dict(arguments))
        content = [
            {"type": "text", "text": block.text}
            for block in result.content
            if hasattr(block, "text")
        ]
        return bool(result.is_error), content
