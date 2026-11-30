"""Ids of new features, as the editor makes them: the layer's prefix and the first free
number (`racks-3`), never one the sketch, the floor's drawings or the operation took."""

import re
from collections.abc import Container
from typing import Final

_NOT_ALLOWED: Final = re.compile(r"[^a-z0-9._-]+")


def id_prefix(layer: str) -> str:
    """`zone:storage` → `zone-storage`; `item` for a layer with nothing to keep."""
    return _NOT_ALLOWED.sub("-", layer.lower()).strip("-._") or "item"


def new_id(prefix: str, *taken: Container[str]) -> str:
    """`{prefix}-{n}`, the first `n` from 1 that none of `taken` holds."""
    n = 1
    while any(f"{prefix}-{n}" in ids for ids in taken):
        n += 1
    return f"{prefix}-{n}"
