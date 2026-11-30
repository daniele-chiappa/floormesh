"""The tree of places (ADR-0025): zones with a level or a parent, as the map resolved them.

Membership stays geometric (the zone engine's): an entity inside a work centre
drawn in its department is in both. The tree adds what geometry cannot say: a
place named as another's parent holds what its children hold, wherever they
lie.
"""

from collections.abc import Iterable, Mapping

from floormesh.core.zones import Zone


class PlaceTree:
    def __init__(self, zones: Iterable[Zone]) -> None:
        by_id = {zone.id: zone for zone in zones}
        parents = {zone.id: zone.parent for zone in by_id.values() if zone.parent in by_id}
        children: dict[str, list[str]] = {}
        for child, parent in parents.items():
            if parent is not None:
                children.setdefault(parent, []).append(child)
        places = {
            zone.id
            for zone in by_id.values()
            if zone.level is not None or zone.id in parents or zone.id in children
        }
        self._zones: Mapping[str, Zone] = by_id
        self._parents: Mapping[str, str | None] = parents
        self._children = {
            parent: tuple(sorted(kids, key=lambda k: ((by_id[k].name or k).lower(), k)))
            for parent, kids in children.items()
        }
        self.places = frozenset(places)
        """Zones in the tree: with a level, a parent, or children."""

    def zone(self, zone_id: str) -> Zone:
        return self._zones[zone_id]

    def parent(self, zone_id: str) -> str | None:
        return self._parents.get(zone_id)

    def children(self, zone_id: str) -> tuple[str, ...]:
        return self._children.get(zone_id, ())

    def ancestors(self, zone_id: str) -> list[str]:
        """From its parent up to its root."""
        found: list[str] = []
        at = self.parent(zone_id)
        while at is not None and at not in found:  # the map cut cycles; be safe anyway
            found.append(at)
            at = self.parent(at)
        return found

    def with_descendants(self, zone_ids: Iterable[str]) -> frozenset[str]:
        """The zones, and every place under them."""
        found: set[str] = set()
        stack = list(zone_ids)
        while stack:
            zone_id = stack.pop()
            if zone_id not in found:
                found.add(zone_id)
                stack.extend(self.children(zone_id))
        return frozenset(found)

    def holding(self, zone_ids: Iterable[str]) -> frozenset[str]:
        """The places an entity in `zone_ids` is in: those, and the places above them."""
        held: set[str] = set()
        for zone_id in zone_ids:
            if zone_id in self._zones:
                if zone_id in self.places:
                    held.add(zone_id)
                held.update(self.ancestors(zone_id))
        return frozenset(held)

    def depth_first(self, among: Iterable[str] | None = None) -> list[tuple[str, int]]:
        """Places (or those `among` them) root first, each followed by those under it,
        with their depth among the ones listed."""
        wanted = self.places if among is None else self.places & frozenset(among)
        roots = sorted(
            (p for p in wanted if self.parent(p) not in wanted),
            key=lambda p: (self._zones[p].floor, (self._zones[p].name or p).lower(), p),
        )
        order: list[tuple[str, int]] = []

        def visit(zone_id: str, depth: int) -> None:
            order.append((zone_id, depth))
            for child in self.children(zone_id):
                if child in wanted:
                    visit(child, depth + 1)

        for root in roots:
            visit(root, 0)
        return order
