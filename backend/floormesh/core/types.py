"""Constrained scalar types shared by every contract."""

import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from pydantic import AfterValidator, AwareDatetime, BeforeValidator, StringConstraints

Identifier = Annotated[
    str,
    StringConstraints(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"),
]
"""Stable identifier: letters, digits and `. _ : -`, starting with a letter or digit.

`:` is allowed so that connectors can namespace ids (`fleet-a:agv-07`); `/`
is not, so that ids can be used as URL path segments.
"""

EntityId = Identifier
SourceId = Identifier
FloorId = Identifier

Kind = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")]
"""Lower-case slug naming a category: an entity kind (`agv`) or a semantic kind (`wall`)."""

WIDGET_ID_PATTERN = r"^[a-z0-9][a-z0-9._-]*$"
WidgetId = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=WIDGET_ID_PATTERN)]
"""A widget package's id, e.g. `agv-generic`."""

Tag = Annotated[
    str,
    StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$"),
]

Status = Annotated[str, StringConstraints(min_length=1, max_length=64)]

LayerName = Annotated[str, StringConstraints(min_length=1, max_length=255)]
"""Layer name as found in the source file (CAD layer, SVG group label)."""

AssetRef = Annotated[
    str,
    StringConstraints(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$"),
]
"""Reference to a widget, model or other asset by id or relative path."""


def _lowercase(value: str) -> str:
    return value.lower()


Color = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$"), AfterValidator(_lowercase)]
"""sRGB color as `#rrggbb`, normalized to lower case."""


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]
"""Timezone-aware timestamp, normalized to UTC. Naive datetimes are rejected."""


def utc_now() -> datetime:
    return datetime.now(UTC)


_DURATION_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(ms|s|m|h)\s*$")
_DURATION_UNITS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}


def _parse_duration(value: Any) -> Any:
    if isinstance(value, str) and (match := _DURATION_RE.match(value)):
        return timedelta(seconds=float(match[1]) * _DURATION_UNITS[match[2]])
    return value  # numbers (seconds), ISO 8601 and timedelta are handled by pydantic


def _non_negative(value: timedelta) -> timedelta:
    if value < timedelta(0):
        raise ValueError("duration must not be negative")
    return value


Duration = Annotated[timedelta, BeforeValidator(_parse_duration), AfterValidator(_non_negative)]
"""Non-negative duration: `"200ms"`, `"10s"`, `"5m"`, `"1h"`, a number of seconds or ISO 8601."""
