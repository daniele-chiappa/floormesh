"""Claude Code's session, through the Claude Agent SDK (ADR-0071).

The agent has FloorMesh's MCP server and nothing else: Claude Code's own tools are taken
away (`tools=[]`, and each by name besides), no MCP server, settings, skills, plugins,
memory or `CLAUDE.md` is read from the service's disk, and the tools the session reports
at its start are checked before it runs. What the SDK says is translated into the
protocol's events by `Translation`, which the tests run on the SDK's own types.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    McpServerStatus,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from floormesh_agent.protocol import Event, Ready, Start, Text, Tool, ToolResult, TurnEnded
from floormesh_agent.sessions import UnexpectedToolsError
from floormesh_agent.summaries import (
    MCP_SERVER,
    PREFIX,
    summarize_call,
    summarize_result,
    tool_name,
)

BUILT_IN: Final = (
    "Agent",
    "Bash",
    "BashOutput",
    "Edit",
    "ExitPlanMode",
    "Glob",
    "Grep",
    "KillShell",
    "MultiEdit",
    "NotebookEdit",
    "Read",
    "Skill",
    "SlashCommand",
    "Task",
    "TodoWrite",
    "WebFetch",
    "WebSearch",
    "Write",
)
"""Claude Code's own tools, denied by name too: `tools=[]` should leave none of them."""

_ENDS: Final = {
    "success": "done",
    "error_max_turns": "max_turns",
    "error_max_budget_usd": "max_budget",
}

_CONNECTING_CHECKS: Final = 60
"""How many times, half a second apart, to look whether the MCP server has connected."""

_WHY: Final = {
    "max_turns": "the message took as many tool calls and answers as a message may",
    "max_budget": "the conversation's budget is spent",
}

_FAILURES: Final = {
    "authentication_failed": "the agent's service has no valid credentials for Claude",
    "billing_error": "the agent's Claude account cannot pay for more",
    "rate_limit": "the agent's Claude account has reached its usage limits for now: try later",
    "server_error": "Claude's API failed: try again",
}
"""Why the model did not answer, said for the person who asked (not Claude Code's own
words, which speak to whoever runs it: "Please run /login")."""


MCP_TOOL_TIMEOUT_MS: Final = 180_000
"""How long Claude Code lets a tool of FloorMesh's take: a proposal waits for the person."""


def options(start: Start, home: Path) -> ClaudeAgentOptions:
    """The SDK's options for a conversation: FloorMesh's MCP server alone, as `start` says."""
    work = home / "work" / str(start.conversation)
    work.mkdir(parents=True, exist_ok=True)
    return ClaudeAgentOptions(
        tools=[],
        mcp_servers={
            MCP_SERVER: {
                "type": "http",
                "url": start.mcp_url,
                "headers": {"Authorization": f"Bearer {start.mcp_token}"},
            }
        },
        strict_mcp_config=True,
        allowed_tools=[f"{PREFIX}*"],
        disallowed_tools=list(BUILT_IN),
        permission_mode="dontAsk",
        setting_sources=[],
        skills=[],
        plugins=[],
        agents={},
        system_prompt=start.system_prompt,
        model=start.model,
        effort=start.effort,
        max_turns=start.max_turns,
        max_budget_usd=start.max_budget_usd,
        include_partial_messages=True,
        resume=start.resume,
        session_id=None if start.resume else str(uuid.uuid4()),
        cwd=work,
        env={
            "CLAUDE_CONFIG_DIR": str(home / "claude"),
            "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_AUTOUPDATER": "1",
            "DISABLE_TELEMETRY": "1",
            "DISABLE_ERROR_REPORTING": "1",
            # A proposal in a live view waits up to 2 minutes for the person (ADR-0073).
            "MCP_TOOL_TIMEOUT": str(MCP_TOOL_TIMEOUT_MS),
        },
    )


def check_tools(tools: list[str]) -> None:
    """Refuse a session whose agent has any tool but FloorMesh's MCP server's."""
    others = sorted(t for t in tools if not t.startswith(PREFIX))
    if others:
        raise UnexpectedToolsError(f"the agent has tools it must not: {', '.join(others)}")


@dataclass
class Translation:
    """The SDK's messages of a turn, as the protocol's events."""

    turn: int
    spent_before: float = 0.0
    """What the session had cost before this turn: the SDK adds it up."""

    stopped: bool = False
    spent: float = field(default=0.0, init=False)
    failure: str | None = field(default=None, init=False)
    """Why the model did not answer, when it did not."""

    wrote: bool = field(default=False, init=False)
    called: bool = field(default=False, init=False)
    """A tool was called since the agent last wrote: its next words are a new paragraph."""

    def events(self, message: Any) -> Iterator[Event]:
        if isinstance(message, SystemMessage):
            if message.subtype == "init":
                check_tools(list(message.data.get("tools", [])))
        elif isinstance(message, StreamEvent):
            event = message.event
            delta = event.get("delta") if event.get("type") == "content_block_delta" else None
            if (
                message.parent_tool_use_id is None
                and isinstance(delta, dict)
                and delta.get("type") == "text_delta"
                and delta.get("text")
            ):
                text = str(delta["text"])
                if self.wrote and self.called:
                    text = "\n\n" + text
                self.wrote, self.called = True, False
                yield Text(turn=self.turn, delta=text)
        elif isinstance(message, AssistantMessage):
            if message.error is not None:
                self.failure = message.error
            # Its text came already, a piece at a time: only its tool calls are new.
            for block in message.content:
                if isinstance(block, ToolUseBlock):
                    self.called = True
                    yield Tool(
                        turn=self.turn,
                        call=block.id,
                        name=tool_name(block.name),
                        summary=summarize_call(block.input),
                    )
        elif isinstance(message, UserMessage) and isinstance(message.content, list):
            for block in message.content:
                if isinstance(block, ToolResultBlock):
                    failed = bool(block.is_error)
                    yield ToolResult(
                        turn=self.turn,
                        call=block.tool_use_id,
                        ok=not failed,
                        summary=summarize_result(block.content, is_error=failed),
                    )
        elif isinstance(message, ResultMessage):
            yield self._ended(message)

    def _ended(self, result: ResultMessage) -> TurnEnded:
        total = result.total_cost_usd
        cost = max(0.0, total - self.spent_before) if total is not None else None
        self.spent = total if total is not None else self.spent_before
        status = _ENDS.get(result.subtype)
        if self.stopped and status != "done":
            status = "stopped"
        elif status is None or (status == "done" and (result.is_error or self.failure)):
            status = "error"  # a "success" may say the model never answered
        message = _WHY.get(status)
        if status == "error":
            said = result.result or ", ".join(map(str, result.errors or [])) or "failed"
            message = _FAILURES.get(self.failure or "", said)[:1_000]
        return TurnEnded(turn=self.turn, status=status, cost_usd=cost, message=message)


class ClaudeSession:
    """A conversation with Claude Code, through the SDK's client."""

    def __init__(self, start: Start, home: Path) -> None:
        self._start = start
        self._options = options(start, home)
        self._client: ClaudeSDKClient | None = None
        self._spent = 0.0
        self._turn: Translation | None = None

    async def open(self) -> Ready:
        self._client = ClaudeSDKClient(self._options)
        await self._client.connect()
        server = await self._mcp_server()
        if server is None or server["status"] != "connected":
            said = f"{server['status']}: {server.get('error', '')}" if server else "missing"
            raise RuntimeError(f"FloorMesh's MCP server is not connected ({said})")
        tools = tuple(
            name if name.startswith(PREFIX) else f"{PREFIX}{name}"
            for name in (tool["name"] for tool in server.get("tools", []))
        )
        check_tools(list(tools))
        session = self._start.resume or self._options.session_id or str(self._start.conversation)
        return Ready(session_id=session, tools=tools, model=self._start.model)

    async def _mcp_server(self) -> McpServerStatus | None:
        """FloorMesh's MCP server as the session sees it, once it is no longer connecting."""
        assert self._client is not None  # noqa: S101 - open() made it
        for _ in range(_CONNECTING_CHECKS):
            status = await self._client.get_mcp_status()
            server = next((s for s in status["mcpServers"] if s["name"] == MCP_SERVER), None)
            if server is None or server["status"] != "pending":
                return server
            await asyncio.sleep(0.5)
        return server

    async def turn(self, turn: int, text: str) -> AsyncIterator[Event]:
        if self._client is None:
            raise RuntimeError("open the session first")
        self._turn = Translation(turn=turn, spent_before=self._spent)
        await self._client.query(text)
        try:
            async for message in self._client.receive_response():
                for event in self._turn.events(message):
                    yield event
        except UnexpectedToolsError:
            await self._client.interrupt()  # not a call more
            await self.close()
            raise
        self._spent = self._turn.spent

    async def stop(self) -> None:
        if self._client is not None and self._turn is not None:
            self._turn.stopped = True
            await self._client.interrupt()

    async def close(self) -> None:
        if self._client is not None:
            await self._client.disconnect()
            self._client = None
