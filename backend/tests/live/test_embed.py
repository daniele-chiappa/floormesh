"""The embedding protocol's messages (contracts/embed-protocol.md)."""

import pytest
from pydantic import ValidationError

from floormesh.live.embed import (
    EmbedFromHost,
    EmbedFromView,
    EmbedHighlight,
    EmbedLocation,
    EmbedOpenWindow,
    EmbedSearch,
    EmbedSearchResults,
    EmbedSelect,
    EmbedWalls,
)
from floormesh.live.search import SearchResults


def host(message: dict[str, object]) -> object:
    return EmbedFromHost.model_validate(message).root


def test_host_messages_are_told_apart_by_type_and_take_their_defaults() -> None:
    select = host({"type": "floormesh:select", "v": 1, "entity": "agv-1"})
    assert select == EmbedSelect(entity="agv-1", open=True)
    window = host({"type": "floormesh:open-window", "v": 1, "entity": "sw-1"})
    assert window == EmbedOpenWindow(entity="sw-1", template="popup")
    ring = host({"type": "floormesh:highlight", "v": 1, "entity": "agv-1", "color": "#E5534B"})
    assert ring == EmbedHighlight(entity="agv-1", duration_ms=5_000, color="#e5534b")
    slots = host(
        {"type": "floormesh:highlight", "v": 1, "locations": [{"code": "A-1"}, {"code": "B-2"}]}
    )
    assert slots == EmbedHighlight(locations=(EmbedLocation(code="A-1"), EmbedLocation(code="B-2")))
    search = host({"type": "floormesh:search", "v": 1, "query": " SKU-7 "})
    assert search == EmbedSearch(query="SKU-7", show=True)
    assert host({"type": "floormesh:open-window", "v": 1, "tool": "search"}) == EmbedOpenWindow(
        tool="search"
    )
    assert host({"type": "floormesh:walls", "v": 1, "mode": "cut"}) == EmbedWalls(mode="cut")


def test_the_view_answers_a_search() -> None:
    answer = EmbedFromView.model_validate(
        {
            "type": "floormesh:search-results",
            "v": 1,
            "results": {"query": "SKU", "hits": [], "more": [], "problems": []},
        }
    ).root
    assert answer == EmbedSearchResults(results=SearchResults(query="SKU", hits=()))


@pytest.mark.parametrize(
    "message",
    [
        {"type": "floormesh:select", "v": 2, "entity": "agv-1"},  # another version
        {"type": "floormesh:dance", "v": 1},
        {"type": "floormesh:highlight", "v": 1},  # neither an entity nor a place
        {"type": "floormesh:highlight", "v": 1, "entity": "a", "place": {"id": "b", "floor": "f"}},
        {"type": "floormesh:highlight", "v": 1, "entity": "a", "duration_ms": 3_600_000},
        {"type": "floormesh:highlight", "v": 1, "entity": "a", "color": "red"},
        {"type": "floormesh:open-window", "v": 1, "tool": "alarms", "entity": "sw-1"},
        {"type": "floormesh:open-window", "v": 1, "tool": "heatmap"},
        {"type": "floormesh:highlight", "v": 1, "locations": []},  # no location
        {"type": "floormesh:highlight", "v": 1, "entity": "a", "locations": [{"code": "A-1"}]},
        {"type": "floormesh:highlight", "v": 1, "locations": [{"code": "A-1"}] * 501},
        {"type": "floormesh:search", "v": 1, "query": "  "},
        {"type": "floormesh:search", "v": 1, "query": "x" * 65},
        {"type": "floormesh:walls", "v": 1, "mode": "none"},
    ],
)
def test_wrong_host_messages_are_refused(message: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        host(message)
