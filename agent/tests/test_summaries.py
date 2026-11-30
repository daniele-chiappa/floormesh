"""A tool call and its result, each in a line."""

import json

from floormesh_agent.protocol import MAX_SUMMARY
from floormesh_agent.summaries import summarize_call, summarize_result, tool_name


def test_a_call_tells_what_it_acts_on_first_and_counts_what_it_carries() -> None:
    assert tool_name("mcp__floormesh__convert_drawing") == "convert_drawing"
    summary = summarize_call(
        {
            "layer": "RACKS",
            "map": "hall",
            "to": "rack",
            "add": [{}, {}, {}],
            "expect": "1.2",
            "geometry": {"type": "Polygon"},
        }
    )
    assert summary == "map hall, to rack, layer RACKS, add 3 items"


def test_a_result_is_counted_and_a_failure_said() -> None:
    done = json.dumps(
        {"added": ["a", "b"], "removed": [], "etag": "1.4", "check": {"errors": 0, "warnings": 2}}
    )
    assert summarize_result([{"type": "text", "text": done}], is_error=False) == (
        "2 added, 0 removed, check: 0 errors, 2 warnings, draft 1.4"
    )
    assert summarize_result("the draft changed since 1.2", is_error=True) == (
        "the draft changed since 1.2"
    )
    assert summarize_result(
        [{"type": "text", "text": "Floor O0 built.\nmore"}], is_error=False
    ) == ("Floor O0 built.")
    maps = json.dumps({"maps": [{"slug": "hall"}, {"slug": "office"}]})
    assert summarize_result([{"type": "text", "text": maps}], is_error=False) == "2 maps"
    one = json.dumps({"maps": [{"slug": "hall"}]})
    assert summarize_result([{"type": "text", "text": one}], is_error=False) == "1 map"
    long = summarize_result("x " * 400, is_error=True)
    assert len(long) == MAX_SUMMARY
    assert long.endswith("…")


def test_an_image_is_told_without_where_claude_code_keeps_it() -> None:
    kept = "[Image: source: /var/lib/floormesh-agent/claude/projects/x/tool-results/a.png]"
    assert summarize_result([{"type": "text", "text": kept}], is_error=False) == "1 image"
    assert summarize_result([{"type": "image", "data": "…"}], is_error=False) == "1 image"
    both = [{"type": "text", "text": f"{kept}\n{kept}"}]
    assert summarize_result(both, is_error=False) == "2 images"
    shown = [{"type": "text", "text": '{"box": [0, 0, 40, 20]}'}, {"type": "text", "text": kept}]
    assert summarize_result(shown, is_error=False) == "1 image"  # render_floor's
