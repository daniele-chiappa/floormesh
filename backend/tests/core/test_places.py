"""The tree of places, from the zones' resolved parents (ADR-0025)."""

from floormesh.core.places import PlaceTree
from floormesh.core.zones import Zone


def zone(id: str, parent: str | None = None, level: str | None = "unit", **fields: object) -> Zone:
    return Zone.model_validate(
        {
            "id": id,
            "floor": "A1",
            "type": "area",
            "shape": ((0, 0), (1, 0), (1, 1), (0, 1)),
            "parent": parent,
            "level": level,
            **fields,
        }
    )


TREE = PlaceTree(
    [
        zone("hall", level="department", name="Hall"),
        zone("wc-b", "hall", name="Bending"),
        zone("wc-a", "hall", name="Assembly"),
        zone("cell", "wc-a"),
        zone("press", "wc-b", level=None, type="danger"),  # a plain zone naming its place
        zone("dock", level="department"),
        zone("aisle", level=None),  # a plain zone: no place
        zone("lost", "nowhere"),  # a parent the map does not have
    ]
)


def test_places_and_their_relatives() -> None:
    assert TREE.places == {"hall", "wc-a", "wc-b", "cell", "press", "dock", "lost"}
    assert TREE.children("hall") == ("wc-a", "wc-b")  # by name
    assert TREE.parent("lost") is None
    assert TREE.ancestors("cell") == ["wc-a", "hall"]
    assert TREE.with_descendants(["wc-a", "dock"]) == {"wc-a", "cell", "dock"}


def test_what_holds_an_entity_in_some_zones() -> None:
    assert TREE.holding({"cell"}) == {"cell", "wc-a", "hall"}
    assert TREE.holding({"press", "aisle"}) == {"press", "wc-b", "hall"}
    assert TREE.holding({"aisle", "unknown"}) == set()


def test_places_root_first() -> None:
    assert TREE.depth_first() == [
        ("dock", 0),
        ("hall", 0),
        ("wc-a", 1),
        ("cell", 2),
        ("wc-b", 1),
        ("press", 2),
        ("lost", 0),
    ]
    # by name: "Assembly" before "dock"
    assert TREE.depth_first(["wc-a", "cell", "dock"]) == [("wc-a", 0), ("cell", 1), ("dock", 0)]
