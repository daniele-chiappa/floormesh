"""A tool call and its result, each in a line for the chat: never their whole arguments or
results, which stay between the agent and FloorMesh's MCP server (ADR-0071)."""

import json
import re
from collections.abc import Mapping
from typing import Any, Final

from floormesh_agent.protocol import MAX_SUMMARY

MCP_SERVER: Final = "floormesh"
PREFIX: Final = f"mcp__{MCP_SERVER}__"
"""What Claude Code calls FloorMesh's tools: `mcp__floormesh__convert_drawing`."""

_FIRST: Final = ("map", "floor", "version", "to", "layer", "preset", "tool", "shape", "path")
"""Arguments that say most of a call, told first."""

_COUNTED: Final = ("added", "changed", "removed", "hidden", "shown", "rooms", "features")


def tool_name(name: str) -> str:
    """FloorMesh's name of a tool, without Claude Code's prefix."""
    return name.removeprefix(PREFIX)


def _clip(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MAX_SUMMARY else text[: MAX_SUMMARY - 1] + "…"


def _value(value: Any) -> str | None:
    if isinstance(value, bool | int | float):
        return str(value)
    if isinstance(value, str):
        return value if len(value) <= 40 else value[:39] + "…"
    if isinstance(value, list | tuple):
        return f"{len(value)} item{'s' if len(value) != 1 else ''}"
    return None


def summarize_call(arguments: Mapping[str, Any]) -> str:
    """`map hall, floor B1, add 3 items`: the arguments a person would want to see."""
    keys = [k for k in _FIRST if k in arguments] + sorted(k for k in arguments if k not in _FIRST)
    parts = []
    for key in keys:
        if key in ("expect", "check"):
            continue
        shown = _value(arguments[key])
        if shown is not None:
            parts.append(f"{key} {shown}")
    return _clip(", ".join(parts))


def _content_text(content: Any) -> str:
    """The text of a tool result as the SDK hands it: a string, or blocks of text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = [
            b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"
        ]
        return "\n".join(texts)
    return ""


def _count(n: int, plural: str) -> str:
    """`2 maps`, `1 map`."""
    return f"{n} {plural[:-1] if n == 1 and plural.endswith('s') else plural}"


_IMAGE: Final = re.compile(r"\[Image: [^\]]*\]")
"""How Claude Code tells of an image a tool gave, with where it keeps it: not to be shown."""


def summarize_result(content: Any, *, is_error: bool) -> str:
    """What came of a call, in a line: counts and the draft's ETag, or why it failed."""
    text = _content_text(content)
    images = len(_IMAGE.findall(text))
    if isinstance(content, list):
        images += sum(1 for b in content if isinstance(b, dict) and b.get("type") == "image")
    text = _IMAGE.sub("", text).strip()
    if images and not text:
        return _count(images, "images")
    if is_error:
        return _clip(text or "failed")
    try:
        result = json.loads(text)
    except (ValueError, TypeError):
        return _clip(text.splitlines()[0] if text else "done")
    if not isinstance(result, dict):
        return _clip(text)
    parts = []
    for key in _COUNTED:
        value = result.get(key)
        if isinstance(value, list):
            parts.append(f"{len(value)} {key}")
        elif isinstance(value, int) and not isinstance(value, bool):
            parts.append(f"{value} {key}")
    check = result.get("check")
    if isinstance(check, dict):
        errors, warnings = check.get("errors"), check.get("warnings")
        if isinstance(errors, int) and isinstance(warnings, int):
            parts.append(f"check: {errors} errors, {warnings} warnings")
    if isinstance(result.get("etag"), str):
        parts.append(f"draft {result['etag']}")
    if not parts and images:  # a picture of the map, and where it is: the picture
        parts = [_count(images, "images")]
    if not parts:  # a listing: how many it holds
        parts = [_count(len(v), k) for k, v in result.items() if isinstance(v, list)][:1]
    return _clip(", ".join(parts) if parts else "done")
