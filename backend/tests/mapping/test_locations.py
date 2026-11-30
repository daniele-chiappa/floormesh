"""A floor's storage locations (ADR-0040): racks' slots with codes, and those drawn by hand."""

import json
from typing import Any

import pytest

from floormesh.core.locations import LocationIndex
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.locations import locations_of
from floormesh.mapping.manifest import SiteManifest


def scene(*features: dict[str, Any]) -> Any:
    data = json.dumps({"type": "FeatureCollection", "features": list(features)}).encode()
    manifest = SiteManifest.model_validate(
        {"site": "s", "floors": [{"id": "W1", "sources": [{"file": "sketch/W1.geojson"}]}]}
    )
    return SitePipeline().build(manifest, {"sketch/W1.geojson": data}).floors["W1"].scene


def rack(**properties: Any) -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[0, 1.2], [5.4, 1.2]]},
        "properties": {"layer": "racks", "generator": "rack", "id": "A", **properties},
    }


def test_a_rack_s_slots_are_boxes_along_it_level_by_level() -> None:
    locations = list(
        locations_of(
            scene(
                rack(
                    type="pallet",
                    depth=2.4,
                    double_sided=True,
                    slots_per_bay=2,
                    level_heights=[1.5, 1.2],
                    base_z=0.5,
                    code_pattern="{aisle}-{column}-{level}{slot}",
                    aisle="1",
                    aisle_b="2",
                    codes="1/1/1/1=",  # a column in the way
                )
            ),
            "hall",
        )
    )

    assert len(locations) == 2 * 2 * 2 * 2 - 1
    first = locations[0]  # bay 1, level 1, slot 2: the first slot has no location
    assert (first.code, first.map, first.floor, first.source) == ("1-1-12", "hall", "W1", "A")
    assert (first.bay, first.level, first.slot, first.side) == (1, 1, 2, 1)
    # 2.7 m bays of two 1.35 m slots; the first side from the line's right, 1.2 m deep.
    assert first.footprint == ((1.35, 0.0), (2.7, 0.0), (2.7, 1.2), (1.35, 1.2))
    assert (first.base, first.height) == (0.5, 1.5)
    top = next(loc for loc in locations if loc.code == "2-2-22")
    assert top.footprint == ((4.05, 1.2), (5.4, 1.2), (5.4, 2.4), (4.05, 2.4))
    assert (top.base, top.height) == pytest.approx((2.0, 1.2))


def test_locations_drawn_by_hand_and_racks_without_codes() -> None:
    drawn = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [10, 10]},
        "properties": {"layer": "locations", "generator": "location", "id": "d", "code": "DOCK"},
    }

    [dock] = locations_of(scene(rack(type="pallet"), drawn), "hall")

    assert (dock.code, dock.source, dock.bay, dock.base, dock.height) == ("DOCK", "d", None, 0, 0)
    assert len(dock.footprint) == 4


def test_the_index_finds_them_by_map_floor_and_code() -> None:
    index = LocationIndex()
    racks = scene(rack(type="shelving", code_pattern="A-{column:02}"))
    index.replace([*locations_of(racks, "hall"), *locations_of(racks, "yard")])

    found = index.find("hall", prefix="a-0", limit=3)

    assert [loc.code for loc in found.locations] == ["A-01", "A-02", "A-03"]
    assert found.total == 5  # 5.4 m of 1 m bays
    assert index.get("hall", "A-04") is not None
    assert index.get("hall", "A-99") is None
    assert index.find("hall", floor="Z9").total == 0
    assert (index.count(), index.count("yard")) == (10, 5)
