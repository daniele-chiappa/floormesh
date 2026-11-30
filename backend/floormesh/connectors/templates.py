"""Placeholder templates: `badge-{badge}`, `alerts/{event.zone.id}` (no code, no logic).

A placeholder is `{name}`; what a name means is up to the caller's lookup (a
topic capture, a JSONPath, a dotted path into an event). `{{` and `}}` stand
for literal braces. A template that is exactly one placeholder can keep the
value's type (`render_value`), so a JSON payload template can hold numbers.
"""

import json
import re
from collections.abc import Callable, Mapping
from typing import Any, Final

_TOKEN = re.compile(r"\{\{|\}\}|\{([^{}]*)\}")


class _Missing:
    def __repr__(self) -> str:
        return "MISSING"


MISSING: Final = _Missing()
"""Returned by lookups for names that have no value."""

type Lookup = Callable[[str], Any]


class TemplateError(ValueError):
    pass


def placeholders(template: str) -> list[str]:
    """Names used by the template, in order; raises `TemplateError` on stray braces."""
    names = []
    for match in _TOKEN.finditer(template):
        if match[0] in ("{{", "}}"):
            continue
        name = match[1].strip()
        if not name:
            raise TemplateError(f"empty placeholder in {template!r}")
        names.append(name)
    rest = _TOKEN.sub("", template)
    if "{" in rest or "}" in rest:
        raise TemplateError(f"unbalanced brace in {template!r}; write {{{{ or }}}} for a brace")
    return names


def as_text(value: Any) -> str:
    """How a value reads inside a string: JSON for booleans, null, lists and mappings."""
    if isinstance(value, str):
        return value
    if value is None or isinstance(value, bool | list | tuple | dict):
        return json.dumps(value, separators=(",", ":"), default=str)
    return str(value)


def render(template: str, lookup: Lookup, *, escape: Callable[[str], str] = str) -> Any:
    """The template with its placeholders replaced, or `MISSING` if any lookup has no value.

    `escape` is applied to each substituted value (not to the template's own text).
    """
    missing = False

    def replace(match: re.Match[str]) -> str:
        nonlocal missing
        if match[0] == "{{":
            return "{"
        if match[0] == "}}":
            return "}"
        value = lookup(match[1].strip())
        if value is MISSING:
            missing = True
            return ""
        return escape(as_text(value))

    text = _TOKEN.sub(replace, template)
    return MISSING if missing else text


def single_placeholder(template: str) -> str | None:
    """The name, when the whole template is one placeholder (`{event.ts}`)."""
    match = _TOKEN.fullmatch(template.strip())
    if match is None or match[0] in ("{{", "}}"):
        return None
    return match[1].strip()


def render_value(template: str, lookup: Lookup) -> Any:
    """Like `render`, but a lone placeholder keeps its value's type."""
    name = single_placeholder(template)
    if name is not None:
        return lookup(name)
    return render(template, lookup)


def dotted_lookup(context: Mapping[str, Any]) -> Lookup:
    """Look names up as dotted paths (`event.zone.id`, `entity.tags.0`); unknown → `None`."""

    def lookup(name: str) -> Any:
        value: Any = context
        for part in name.split("."):
            if isinstance(value, dict) and part in value:
                value = value[part]
            elif isinstance(value, list) and part.lstrip("-").isdigit():
                index = int(part)
                if not -len(value) <= index < len(value):
                    return None
                value = value[index]
            else:
                return None
        return value

    return lookup
