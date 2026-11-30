"""Areas united into zones of a use (ADR-0062)."""

from typing import Any

import pytest

from floormesh.mapping.importers.geojson import geometry_of
from floormesh.mapping.sketch import SketchFeature
from floormesh.mapping.unions import UnionError, zone_from_union


def area(id: str, x0: float, y0: float, x1: float, y1: float, **properties: Any) -> SketchFeature:
    ring = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
    return SketchFeature.model_validate(
        {
            "geometry": {"type": "Polygon", "coordinates": [ring]},
            "properties": {"id": id, "layer": "rooms", "generator": "zone", "type": "room",
                           **properties},
        }
    )  # fmt: skip


# Three offices side by side, 10 cm walls between them.
OFFICES = [area("a", 0, 0, 4, 5), area("b", 4.1, 0, 8, 5), area("c", 8.1, 0, 12, 5)]


def test_rooms_side_by_side_make_one_zone_across_the_walls_between_them() -> None:
    found = zone_from_union(OFFICES, "walkway", "People")

    (zone,) = found.zones
    properties = zone.properties.as_shape_properties()
    assert (zone.properties.layer, zone.properties.generator) == ("zone:walkway", "zone")
    assert (properties["type"], zone.properties.name, zone.properties.id) == (
        "walkway", "People", None,
    )  # fmt: skip
    assert geometry_of(zone).equals(geometry_of(area("all", 0, 0, 12, 5)))  # walls bridged


def test_pieces_apart_make_a_zone_each_the_largest_first() -> None:
    far = area("far", 30, 0, 33, 3, layer="floor", generator="floor")
    found = zone_from_union([*OFFICES, far], "agv", "AGV", gap=0.05)

    assert [z.properties.name for z in found.zones] == ["AGV 1", "AGV 2", "AGV 3", "AGV 4"]
    assert [round(geometry_of(z).area, 2) for z in found.zones] == [20, 19.5, 19.5, 9]
    assert [geometry_of(z).bounds[0] for z in found.zones] == [0, 4.1, 8.1, 30]


def test_a_courtyard_stays_a_hole_and_a_zone_widens_with_a_room() -> None:
    ring = SketchFeature.model_validate(
        {
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [[0, 0], [20, 0], [20, 20], [0, 20], [0, 0]],
                    [[5, 5], [15, 5], [15, 15], [5, 15], [5, 5]],
                ],
            },
            "properties": {"id": "ring", "layer": "floor", "generator": "floor"},
        }
    )
    agv = area("agv", 20, 0, 30, 4, layer="zone:agv", type="agv")
    (zone,) = zone_from_union([ring, agv], "agv").zones

    assert len(zone.geometry.coordinates) == 2  # its hole
    assert geometry_of(zone).area == pytest.approx(400 - 100 + 40)
    assert zone.properties.name is None


def test_only_areas_unite() -> None:
    line = SketchFeature.model_validate(
        {
            "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
            "properties": {"id": "wall", "layer": "walls", "generator": "wall"},
        }
    )
    with pytest.raises(UnionError, match="wall is no area"):
        zone_from_union([*OFFICES, line], "agv")
