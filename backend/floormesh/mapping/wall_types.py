"""The built-in kinds of walls (iteration 18, ADR-0062): what the Wall tool offers, and
what a wall of one of these `type`s is unless it says otherwise. A map may have its own
(`SiteManifest.wall_types`); one of the same id is the map's version."""

from collections.abc import Mapping
from typing import Final

from floormesh.mapping.manifest import SiteManifest, WallType

BUILT_IN: Final = (
    WallType(id="masonry-30", name="Masonry 30 cm", thickness=0.3, to_storey=True,
             side="inside", color="#a39a8f"),
    WallType(id="drywall-10", name="Drywall 10 cm", thickness=0.1, to_storey=True,
             color="#d6d2ca"),
    WallType(id="fence-2", name="Fence 2 m", thickness=0.05, height=2.0, color="#7a8088",
             keep_whole=True),
    WallType(id="glass-12", name="Glass wall", thickness=0.12, to_storey=True,
             color="#9ec5e8", keep_whole=True, opacity=0.35),
    WallType(id="sandwich-10", name="Sandwich panel 10 cm", thickness=0.1, to_storey=True,
             side="inside", color="#c3c9cf"),
    WallType(id="concrete-20", name="Concrete 20 cm", thickness=0.2, to_storey=True,
             color="#8f9396"),
    WallType(id="brick-25", name="Exposed brick 25 cm", thickness=0.25, to_storey=True,
             side="inside", color="#b5653f", finish="brick"),
)  # fmt: skip


def wall_types(manifest: SiteManifest | None = None) -> Mapping[str, WallType]:
    """The kinds of walls a map has: the built-in ones, and its own over them."""
    found = {kind.id: kind for kind in BUILT_IN}
    if manifest is not None:
        found.update((kind.id, kind) for kind in manifest.wall_types)
    return found
