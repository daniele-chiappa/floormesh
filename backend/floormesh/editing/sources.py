"""A drawing's source written into a manifest, as the import assistant writes it
(`drawing-import.ts`'s `withSource`): the source of the same file replaced, what the
assistant does not manage kept, a catch-all rule added so that every other layer is
drawn as it is."""

from collections.abc import Mapping
from typing import Any, Final

DEFAULT_LAYER_RULES: Final[tuple[dict[str, Any], ...]] = (
    {"match": "(?i)^(walls?|muri|a-wall)$", "generator": "wall",
     "params": {"height": 4.5, "thickness": 0.2}},
    {"match": "(?i)^racks?$", "generator": "rack",
     "params": {"levels": 5, "level_height": 1.2, "depth": 1.1}},
    {"match": "(?i)^zone[:_-](?P<type>\\w+)$", "generator": "zone", "params": {"opacity": 0.3}},
    {"match": "(?i)^floor$", "generator": "floor"},
    {"match": "(?i)^(anchors|a-anno)$", "generator": "ignore"},
    {"match": ".*", "generator": "passthrough"},
)  # fmt: skip
"""What a new manifest's layers become, the editor's and the assistant's alike."""

MANAGED: Final = frozenset(
    {"file", "units", "offset", "rotation", "skip_hidden", "layers", "blocks", "crop", "merge",
     "simplify", "min_size"}
)  # fmt: skip
"""A source's fields the assistant sets: the others (`blocks_as_points`...) are kept."""

CATCH_ALL: Final = ".*"


def with_source(
    manifest: Mapping[str, Any] | None,
    site: Mapping[str, str],
    floor: Mapping[str, str],
    source: Mapping[str, Any],
    draw_every_layer: bool,
    north: float | None = None,
) -> dict[str, Any]:
    """The manifest with `source` on its floor, in place of the source of the same file
    there; a new manifest starts with `DEFAULT_LAYER_RULES`."""
    named = {"name": floor["name"]} if floor.get("name") else {}
    pointed = {"north": north} if north is not None else {}
    if not manifest:
        return {
            "site": site["id"],
            "title": site["title"],
            **pointed,
            "floors": [{"id": floor["id"], **named, "elevation": 0, "sources": [dict(source)]}],
            "layer_rules": [dict(rule) for rule in DEFAULT_LAYER_RULES],
        }
    floors = [dict(f) for f in manifest.get("floors") or []]
    at = next((i for i, f in enumerate(floors) if f.get("id") == floor["id"]), None)
    existing: dict[str, Any] = (
        floors[at] if at is not None else {"id": floor["id"], **named, "elevation": 0}
    )
    sources = [dict(s) for s in existing.get("sources") or []]
    same = next((i for i, s in enumerate(sources) if s.get("file") == source["file"]), None)
    if same is not None:
        kept = {key: value for key, value in sources[same].items() if key not in MANAGED}
        sources[same] = {**kept, **source}
    else:
        sources.append(dict(source))
    changed = {**existing, "sources": sources}
    if at is not None:
        floors[at] = changed
    else:
        floors.append(changed)
    rules = [dict(r) for r in manifest.get("layer_rules") or []]
    if draw_every_layer and not any(r.get("match") == CATCH_ALL for r in rules):
        rules.append({"match": CATCH_ALL, "generator": "passthrough"})
    return {**manifest, **pointed, "floors": floors, "layer_rules": rules}


def draws_every_layer(manifest: Mapping[str, Any] | None) -> bool:
    """Whether a manifest already draws layers no rule names (a catch-all rule)."""
    if not manifest:
        return True  # a new manifest starts with one
    return any(r.get("match") == CATCH_ALL for r in manifest.get("layer_rules") or [])
