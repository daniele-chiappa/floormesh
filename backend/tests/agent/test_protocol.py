"""The agent's protocols (ADR-0071, ADR-0072, contracts/agent-protocol.md)."""

import uuid

import pytest
from pydantic import ValidationError

from floormesh.agent.protocol import (
    MAX_SELECTION,
    AgentConversation,
    AgentDecide,
    AgentFromBackend,
    AgentFromEditor,
    AgentFromService,
    AgentFromView,
    AgentLimits,
    AgentOpen,
    AgentProposal,
    AgentProposed,
    AgentSay,
    AgentShow,
    AgentStop,
    AgentText,
    AgentToEditor,
    AgentTool,
    AgentToView,
    AgentTurnEnded,
    AgentTurnRecord,
    AgentUndo,
    AgentViewSay,
    AlarmProposal,
    AssignmentProposal,
    Attachment,
    EditorContext,
    SelectedElement,
    ServiceReady,
    ServiceStart,
    ShownOnMap,
    ViewBox,
    ViewContext,
)


def editor(message: dict[str, object]) -> object:
    return AgentFromEditor.model_validate(message).root


def test_the_editor_s_messages_are_told_apart_by_type_and_take_their_defaults() -> None:
    assert editor({"type": "open", "v": 1}) == AgentOpen(conversation=None)
    known = uuid.uuid4()
    assert editor({"type": "open", "v": 1, "conversation": str(known)}) == AgentOpen(
        conversation=known
    )
    assert editor({"type": "stop", "v": 1}) == AgentStop()
    assert editor({"type": "undo", "v": 1}) == AgentUndo()
    said = editor(
        {
            "type": "say",
            "v": 1,
            "text": "  rows of racks here  ",
            "context": {
                "floor": "O0",
                "selection": [{"id": "rack-1", "kind": "rack"}],
                "selected": 1,
                "view_box": {"min_x": 0, "min_y": 0, "max_x": 40, "max_y": 20},
            },
            "attachments": [{"path": "drawings/plan.dxf", "floor": "O0"}],
        }
    )
    assert said == AgentSay(
        text="rows of racks here",
        context=EditorContext(
            floor="O0",
            selection=(SelectedElement(id="rack-1", kind="rack"),),
            selected=1,
            view_box=ViewBox(min_x=0, min_y=0, max_x=40, max_y=20),
        ),
        attachments=(Attachment(path="drawings/plan.dxf", floor="O0"),),
    )


@pytest.mark.parametrize(
    "message",
    [
        {"type": "say", "v": 2, "text": "hi"},  # another version
        {"type": "dance", "v": 1},
        {"type": "say", "v": 1, "text": "   "},  # nothing said
        {"type": "say", "v": 1, "text": "x" * 20_001},
        {"type": "say", "v": 1, "text": "hi", "mood": "good"},  # unknown field
        {"type": "say", "v": 1, "text": "hi", "attachments": [{"path": "../secrets"}]},
        {"type": "say", "v": 1, "text": "hi", "attachments": [{"path": "/etc/passwd"}]},
        {"type": "say", "v": 1, "text": "hi", "attachments": [{"path": "a/./b.dxf"}]},
        {
            "type": "say",
            "v": 1,
            "text": "hi",
            "context": {"view_box": {"min_x": 5, "min_y": 0, "max_x": 5, "max_y": 1}},
        },
        {
            "type": "say",
            "v": 1,
            "text": "hi",
            "context": {"selection": [{"id": f"e{i}"} for i in range(MAX_SELECTION + 1)]},
        },
        {"type": "open", "v": 1, "conversation": "not-a-uuid"},
    ],
)
def test_the_editor_s_wrong_messages_are_refused(message: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AgentFromEditor.model_validate(message)


def test_the_backend_tells_the_editor_the_conversation_and_what_the_agent_does() -> None:
    conversation = AgentConversation(
        id=uuid.uuid4(),
        map="demo-plant",
        status="idle",
        limits=AgentLimits(model="claude-opus-5-5", max_turns=40, max_budget_usd=5),
    )
    sent = AgentToEditor(conversation).model_dump(mode="json")
    assert (sent["type"], sent["v"], sent["turns"]) == ("conversation", 1, [])
    assert AgentToEditor.model_validate(sent).root == conversation
    tool = AgentToEditor.model_validate(
        {
            "type": "tool",
            "v": 1,
            "turn": 1,
            "call": "t1",
            "name": "convert_drawing",
            "summary": "floor O0: 42 lines to walls",
        }
    ).root
    assert tool == AgentTool(
        turn=1, call="t1", name="convert_drawing", summary="floor O0: 42 lines to walls"
    )
    with pytest.raises(ValidationError):  # turns count from 1
        AgentToEditor.model_validate({"type": "text", "v": 1, "turn": 0, "delta": "a"})
    with pytest.raises(ValidationError):  # a summary, not a dump
        AgentTool(turn=1, call="t1", name="edit_features", summary="x" * 301)


def test_the_backend_and_the_service_speak_the_same_events() -> None:
    start = AgentFromBackend.model_validate(
        {
            "type": "start",
            "v": 1,
            "conversation": str(uuid.uuid4()),
            "system_prompt": "You work on a map's draft.",
            "mcp_url": "http://backend:8000/mcp",
            "mcp_token": "fma_secret",
            "model": "claude-opus-5-5",
            "max_turns": 40,
            "max_budget_usd": 5,
        }
    ).root
    assert isinstance(start, ServiceStart)
    assert (start.effort, start.resume) == ("medium", None)
    ready = AgentFromService.model_validate(
        {
            "type": "ready",
            "v": 1,
            "session_id": "s-1",
            "tools": ["mcp__floormesh__list_maps"],
            "model": "claude-opus-5-5",
        }
    ).root
    assert ready == ServiceReady(
        session_id="s-1", tools=("mcp__floormesh__list_maps",), model="claude-opus-5-5"
    )
    assert AgentFromService.model_validate(
        {"type": "text", "v": 1, "turn": 2, "delta": "Done."}
    ).root == AgentText(turn=2, delta="Done.")
    ended = AgentFromService.model_validate(
        {
            "type": "turn_ended",
            "v": 1,
            "turn": 2,
            "status": "max_budget",
            "cost_usd": 5.02,
            "message": "the conversation's budget is spent",
        }
    ).root
    assert ended == AgentTurnEnded(
        turn=2,
        status="max_budget",
        cost_usd=5.02,
        message="the conversation's budget is spent",
        undoable=False,
    )
    with pytest.raises(ValidationError):  # a service never opens a conversation in the editor
        AgentFromService.model_validate(
            {
                "type": "conversation",
                "v": 1,
                "id": str(uuid.uuid4()),
                "map": "m",
                "status": "idle",
                "limits": {"model": "m", "max_turns": 1, "max_budget_usd": 1},
            }
        )


def test_a_view_says_what_it_shows_and_cannot_undo() -> None:
    said = AgentFromView.model_validate(
        {
            "type": "say",
            "v": 1,
            "text": "  Where is this AGV going?  ",
            "context": {
                "floor": "P1",
                "selected": "agv-03",
                "windows": ["agv-03", "wb-12"],
                "view_box": {"min_x": 0, "min_y": 0, "max_x": 80, "max_y": 40},
                "replay_at": "2026-11-18T09:15:00Z",
            },
        }
    ).root
    assert isinstance(said, AgentViewSay)
    assert said.text == "Where is this AGV going?"
    assert said.context == ViewContext(
        floor="P1",
        selected="agv-03",
        windows=("agv-03", "wb-12"),
        view_box=ViewBox(min_x=0, min_y=0, max_x=80, max_y=40),
        replay_at=said.context.replay_at if said.context else None,
    )
    for wrong in (
        {"type": "undo", "v": 1},  # nothing to undo in a view
        {"type": "say", "v": 1, "text": "x", "attachments": [{"path": "drawings/a.dxf"}]},
        {"type": "say", "v": 1, "text": "x", "context": {"windows": ["w"] * 21}},
    ):
        with pytest.raises(ValidationError):
            AgentFromView.model_validate(wrong)


def test_the_agent_shows_entities_places_or_locations_on_the_person_s_map() -> None:
    shown = AgentToView.model_validate(
        {
            "type": "show",
            "v": 1,
            "turn": 2,
            "shown": {
                "floor": "P1",
                "entities": ["agv-03"],
                "places": [{"id": "dept-b", "floor": "P1"}],
                "locations": [{"code": "05A-07-B1"}],
                "note": "stopped at the dock since 09:12",
            },
        }
    ).root
    assert isinstance(shown, AgentShow)
    assert shown.shown.entities == ("agv-03",)
    with pytest.raises(ValidationError):  # something to show
        ShownOnMap(floor="P1")
    with pytest.raises(ValidationError):  # fifty at most
        ShownOnMap(entities=tuple(f"agv-{i}" for i in range(51)))


def test_a_conversation_is_on_a_map_or_on_a_view() -> None:
    limits = AgentLimits(model="claude-opus-5-5", max_turns=40, max_budget_usd=5)
    on_view = AgentConversation(id=uuid.uuid4(), view="logistics", status="idle", limits=limits)
    assert AgentToView(on_view).model_dump(mode="json")["view"] == "logistics"
    for subjects in ({}, {"map": "demo-plant", "view": "logistics"}):
        with pytest.raises(ValidationError):
            AgentConversation.model_validate(
                {"id": str(uuid.uuid4()), "status": "idle", "limits": limits} | subjects
            )


def test_a_view_says_yes_or_no_to_what_the_agent_proposes() -> None:
    proposal = uuid.uuid4()
    decided = AgentFromView.model_validate(
        {"type": "decide", "v": 1, "proposal": str(proposal), "yes": True}
    ).root
    assert decided == AgentDecide(proposal=proposal, yes=True)
    for wrong in (
        {"type": "decide", "v": 1, "proposal": str(proposal)},  # yes or no
        {"type": "decide", "v": 1, "proposal": "AL-12", "yes": False},
    ):
        with pytest.raises(ValidationError):
            AgentFromView.model_validate(wrong)
    # An editor has nothing to decide: the agent there works on the draft itself.
    with pytest.raises(ValidationError):
        AgentFromEditor.model_validate(
            {"type": "decide", "v": 1, "proposal": str(proposal), "yes": True}
        )


def test_the_agent_proposes_one_action_of_a_kind_with_what_it_needs() -> None:
    at = "2026-11-20T10:00:00Z"
    sent = AgentToView.model_validate(
        {
            "type": "proposal",
            "v": 1,
            "turn": 2,
            "proposal": {
                "id": str(uuid.uuid4()),
                "action": {"kind": "alarm", "alarm": str(uuid.uuid4()), "do": "acknowledge",
                           "note": "  The fitter is on his way  "},
                "text": "Acknowledge the alarm of wb-a2",
                "phrase": {"key": "alarm.acknowledge", "params": {"subject": "wb-a2"}},
                "why": "It has been open for 20 minutes.",
                "shown": {"entities": ["wb-a2"]},
                "until": at,
                "at": at,
            },
        }
    ).root  # fmt: skip
    assert isinstance(sent, AgentProposed)
    proposal = sent.proposal
    assert isinstance(proposal.action, AlarmProposal)
    assert proposal.action.note == "The fitter is on his way"
    assert proposal.phrase is not None
    assert proposal.phrase.params == {"subject": "wb-a2"}
    assert proposal.status == "waiting"
    alarm = str(uuid.uuid4())
    for action in (
        {"kind": "alarm", "alarm": alarm, "do": "shelve"},  # for how long?
        {"kind": "alarm", "alarm": alarm, "do": "shelve", "duration": "PT25H"},  # a day at most
        {"kind": "alarm", "alarm": alarm, "do": "acknowledge", "duration": "PT1H"},
        {"kind": "alarm", "alarm": alarm, "do": "close"},  # not something a view does
        {"kind": "evacuation", "do": "call"},  # left to people
        {"kind": "assignment", "do": "assign", "person": "who-0123456789abcdef"},  # to what?
        {"kind": "assignment", "do": "end"},  # which?
        {"kind": "stop_reason", "entity": "wb-a2", "stop": str(uuid.uuid4()), "reason": ""},
        {"kind": "entity_action", "entity": "wb-a2", "action": "start",
         "fields": {f"f{i}": i for i in range(40)}},
    ):  # fmt: skip
        with pytest.raises(ValidationError):
            AgentProposal.model_validate(
                {"id": str(uuid.uuid4()), "action": action, "text": "-", "until": at, "at": at}
            )
    shelved = AgentProposal.model_validate(
        {"id": str(uuid.uuid4()), "action": {"kind": "alarm", "alarm": alarm, "do": "shelve",
         "duration": "PT2H"}, "text": "Shelve it for 2 hours", "until": at, "at": at}
    )  # fmt: skip
    assert isinstance(shelved.action, AlarmProposal)
    assigned = AssignmentProposal.model_validate(
        {"do": "assign", "person": "who-0123456789abcdef",
         "target": {"kind": "entity", "id": "wb-a2"}, "shift": "morning", "date": "2026-11-20"}
    )  # fmt: skip
    assert assigned.target is not None
    assert assigned.target.id == "wb-a2"


def test_a_turn_keeps_what_the_agent_proposed_with_how_it_ended() -> None:
    at = "2026-11-20T10:00:00Z"
    record = AgentTurnRecord.model_validate(
        {
            "turn": 1,
            "said": "Stop AGV 3",
            "reply": "Done.",
            "at": at,
            "proposals": [
                {"id": str(uuid.uuid4()),
                 "action": {"kind": "entity_action", "entity": "agv-03", "action": "stop"},
                 "text": "Stop agv-03 where it is", "status": "done", "outcome": "done",
                 "until": at, "at": at},
            ],
        }
    )  # fmt: skip
    assert [p.status for p in record.proposals] == ["done"]
    assert (
        AgentTurnRecord.model_validate({"turn": 1, "said": "-", "reply": "-", "at": at}).proposals
        == ()
    )
