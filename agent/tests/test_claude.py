"""Claude Code's session: its options, and the SDK's messages as the protocol's events."""

import uuid
from pathlib import Path

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from floormesh_agent.claude import BUILT_IN, Translation, check_tools, options
from floormesh_agent.protocol import Start, Text, Tool, ToolResult, TurnEnded
from floormesh_agent.sessions import UnexpectedToolsError


def start(**kw: object) -> Start:
    fields: dict[str, object] = {
        "conversation": uuid.uuid4(),
        "system_prompt": "You work on a map's draft.",
        "mcp_url": "http://backend:8000/mcp",
        "mcp_token": "fma_secret",
        "model": "claude-opus-5-5",
        "max_turns": 40,
        "max_budget_usd": 5.0,
    }
    return Start.model_validate(fields | kw)


def test_the_agent_gets_floormesh_s_mcp_server_and_nothing_else(tmp_path: Path) -> None:
    opened = options(start(), tmp_path)
    assert opened.tools == []  # none of Claude Code's own tools
    assert set(BUILT_IN) <= set(opened.disallowed_tools)
    assert opened.mcp_servers == {
        "floormesh": {
            "type": "http",
            "url": "http://backend:8000/mcp",
            "headers": {"Authorization": "Bearer fma_secret"},
        }
    }
    assert opened.strict_mcp_config
    assert opened.allowed_tools == ["mcp__floormesh__*"]
    assert opened.permission_mode == "dontAsk"
    assert (opened.setting_sources, opened.skills, opened.plugins, opened.agents) == (
        [],
        [],
        [],
        {},
    )
    assert opened.env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    assert opened.env["CLAUDE_CONFIG_DIR"] == str(tmp_path / "claude")
    assert opened.env["MCP_TOOL_TIMEOUT"] == "180000"  # a proposal waits up to 2 minutes
    assert (opened.model, opened.effort, opened.max_turns) == ("claude-opus-5-5", "medium", 40)
    assert opened.include_partial_messages
    assert opened.session_id is not None
    assert opened.resume is None
    resumed = options(start(resume="s-1"), tmp_path)
    assert (resumed.resume, resumed.session_id) == ("s-1", None)


def test_a_session_with_other_tools_is_refused() -> None:
    check_tools(["mcp__floormesh__list_maps", "mcp__floormesh__edit_features"])
    with pytest.raises(UnexpectedToolsError, match="Bash"):
        check_tools(["mcp__floormesh__list_maps", "Bash"])
    translation = Translation(turn=1)
    init = SystemMessage(subtype="init", data={"tools": ["mcp__floormesh__list_maps", "Read"]})
    with pytest.raises(UnexpectedToolsError, match="Read"):
        list(translation.events(init))


def stream(text: str, parent: str | None = None) -> StreamEvent:
    return StreamEvent(
        uuid="u",
        session_id="s",
        event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}},
        parent_tool_use_id=parent,
    )


def result(
    subtype: str, cost: float | None, text: str | None = None, *, is_error: bool | None = None
) -> ResultMessage:
    return ResultMessage(
        subtype=subtype,
        duration_ms=1,
        duration_api_ms=1,
        is_error=subtype != "success" if is_error is None else is_error,
        num_turns=1,
        session_id="s",
        total_cost_usd=cost,
        result=text,
    )


def test_a_turn_is_told_a_piece_at_a_time_with_its_calls_in_a_line() -> None:
    turn = Translation(turn=2, spent_before=0.5)
    events: list[object] = []
    for message in (
        stream("Tracing "),
        stream("the walls."),
        stream("(a subagent's text is not the agent's)", parent="toolu_0"),
        AssistantMessage(
            content=[
                TextBlock(text="Tracing the walls."),
                ToolUseBlock(
                    id="toolu_1",
                    name="mcp__floormesh__convert_drawing",
                    input={"map": "hall", "to": "wall", "layer": "WALLS"},
                ),
            ],
            model="claude-opus-5-5",
        ),
        UserMessage(
            content=[
                ToolResultBlock(
                    tool_use_id="toolu_1",
                    content=[{"type": "text", "text": '{"added": ["w1", "w2"], "etag": "1.3"}'}],
                    is_error=False,
                )
            ]
        ),
        stream("Done."),
        result("success", 0.62),
    ):
        events.extend(turn.events(message))
    assert events == [
        Text(turn=2, delta="Tracing "),
        Text(turn=2, delta="the walls."),
        Tool(
            turn=2, call="toolu_1", name="convert_drawing", summary="map hall, to wall, layer WALLS"
        ),
        ToolResult(turn=2, call="toolu_1", ok=True, summary="2 added, draft 1.3"),
        Text(turn=2, delta="\n\nDone."),  # after a call, a new paragraph
        TurnEnded(turn=2, status="done", cost_usd=0.62 - 0.5),
    ]
    assert turn.spent == pytest.approx(0.62)


@pytest.mark.parametrize(
    ("subtype", "stopped", "status", "message"),
    [
        ("error_max_turns", False, "max_turns", "the message took as many"),
        ("error_max_budget_usd", False, "max_budget", "the conversation's budget is spent"),
        ("error_during_execution", True, "stopped", None),
        ("error_during_execution", False, "error", "the API said no"),
    ],
)
def test_how_a_turn_ended_is_told(
    subtype: str, stopped: bool, status: str, message: str | None
) -> None:
    turn = Translation(turn=1, stopped=stopped)
    (ended,) = turn.events(result(subtype, 1.0, "the API said no"))
    assert isinstance(ended, TurnEnded)
    assert ended.status == status
    assert ended.cost_usd == 1.0
    if message is None:
        assert ended.message is None
    else:
        assert ended.message is not None
        assert ended.message.startswith(message)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        ("authentication_failed", "the agent's service has no valid credentials for Claude"),
        (
            "rate_limit",
            "the agent's Claude account has reached its usage limits for now: try later",
        ),
        ("unknown", "Not logged in · Please run /login"),
    ],
)
def test_a_success_that_never_reached_the_model_is_an_error(error: str, message: str) -> None:
    # What Claude Code says when it has no credentials: an answer that is an error, then a
    # result whose subtype is "success" but which is an error.
    turn = Translation(turn=1)
    said = AssistantMessage(
        content=[TextBlock(text="Not logged in · Please run /login")],
        model="<synthetic>",
        error=error,  # type: ignore[arg-type]
    )
    events = [
        *turn.events(said),
        *turn.events(result("success", 0, "Not logged in · Please run /login", is_error=True)),
    ]
    assert events == [TurnEnded(turn=1, status="error", cost_usd=0, message=message)]


def test_a_stopped_turn_that_had_finished_stays_done() -> None:
    (ended,) = Translation(turn=1, stopped=True).events(result("success", 0.1))
    assert isinstance(ended, TurnEnded)
    assert ended.status == "done"
