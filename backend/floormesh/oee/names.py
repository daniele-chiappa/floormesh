"""The names of the hourly totals an OEE is kept in (ADR-0055), in seconds."""

import re
from typing import Final

PLANNED: Final = "oee.planned"
RUN: Final = "oee.run"
SETUP: Final = "oee.setup"
STOP: Final = "oee.stop"
MICRO: Final = "oee.micro"
"""Short stops, counted in `oee.run` too: lost to performance, not to availability."""

IDEAL: Final = "oee.ideal"

PIECES: Final = "oee.pieces"
SCRAP: Final = "oee.scrap"
"""Pieces and scrap, in the engine's live sums only: the widget's own totals keep them."""

MAX_REASON: Final = 22
"""Characters of a reason kept in a total's name (`oee.stop.<reason>`, 32 at most)."""

_NOT_IN_REASONS: Final = re.compile(r"[^a-z0-9_-]+")


def reason_key(value: object) -> str | None:
    """A stop's reason as a total's name has it: `Tooling change` → `tooling_change`."""
    if value is None or isinstance(value, bool):
        return None
    text = _NOT_IN_REASONS.sub("_", str(value).strip().lower()).strip("_")
    return text[:MAX_REASON] or None


def stop_total(reason: str | None) -> str:
    return STOP if reason is None else f"{STOP}.{reason}"


def stopped(total: str | None) -> bool:
    """A stop's total, whatever its reason."""
    return total is not None and (total == STOP or total.startswith(f"{STOP}."))
