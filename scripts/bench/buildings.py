"""Buildings drawn by their walls (iteration 18, ADR-0062): how long the server takes for a
building of about 2,000 wall runs and 1,024 rooms, a grid of 3 m rooms, 10 cm partitions in a
30 cm outer wall; and for the walls of a synthetic plan's double lines.

    docker compose run --rm -T tools bash -c \
      'cd backend && uv run python ../scripts/bench/buildings.py'

Each figure is the best of three runs, in milliseconds.
"""

import json
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import shapely

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from floormesh.editing.buildings import move_building
from floormesh.editing.double_lines import double_line_walls
from floormesh.mapping.buildings import rooms_of
from floormesh.mapping.generators import GeneratorContext
from floormesh.mapping.generators.builtin import WallParams, ZoneGenerator, joined_walls
from floormesh.mapping.shapes import Shape
from floormesh.mapping.sketch import SketchFeature
from floormesh.mapping.wall_types import wall_types

N = 32
"""Rooms along each side."""

ROOM = 3.0


def best(run: Callable[[], Any]) -> tuple[float, Any]:
    times = []
    result = None
    for _ in range(3):
        started = time.perf_counter()
        result = run()
        times.append((time.perf_counter() - started) * 1000)
    return min(times), result


def ids(features: Sequence[SketchFeature]) -> set[str]:
    return {str(f.properties.id) for f in features}


def feature(geometry: dict[str, Any], **properties: Any) -> SketchFeature:
    return SketchFeature.model_validate({"geometry": geometry, "properties": properties})


def grid() -> list[SketchFeature]:
    size = ROOM * N
    ring = [[0, 0], [size, 0], [size, size], [0, size], [0, 0]]
    outline = {"type": "Polygon", "coordinates": [ring]}
    walls = [
        feature(outline, layer="buildings", generator="building", id="b", number="1"),
        feature(outline, layer="walls", generator="wall", id="o", building="b", thickness=0.3,
                side="inside"),
    ]  # fmt: skip
    for i in range(1, N):
        x = ROOM * i
        line_x = {"type": "LineString", "coordinates": [[x, 0], [x, size]]}
        line_y = {"type": "LineString", "coordinates": [[0, x], [size, x]]}
        walls.append(feature(line_x, layer="walls", generator="wall", id=f"x{i}", building="b",
                             thickness=0.1))  # fmt: skip
        walls.append(feature(line_y, layer="walls", generator="wall", id=f"y{i}", building="b",
                             thickness=0.1))  # fmt: skip
    return walls


def main() -> None:
    features = grid()
    shapes = [
        Shape(f.properties.layer, shapely.geometry.shape(f.geometry.model_dump()),
              f.properties.as_shape_properties())
        for f in features
        if f.properties.generator == "wall"
    ]  # fmt: skip
    joins_ms, joined = best(lambda: joined_walls(shapes, lambda _: WallParams(), 4.0, wall_types()))
    runs = sum(len(r) for r in joined.values())
    first_ms, found = best(lambda: rooms_of(features, "b", wall_types()))
    with_rooms = [*features, *found.rooms]
    again_ms, again = best(lambda: rooms_of(with_rooms, "b", wall_types()))
    rooms = [
        Shape(
            "rooms",
            shapely.geometry.shape(r.geometry.model_dump()),
            r.properties.as_shape_properties(),
        )
        for r in found.rooms
    ]
    params = ZoneGenerator.params_model.model_validate({})
    labels_ms, _ = best(
        lambda: ZoneGenerator().generate(rooms, params, GeneratorContext("F0", "rooms", set()))
    )
    plain = [
        {"id": f.properties.id, "geometry": f.geometry.model_dump(),
         "properties": f.properties.model_dump(exclude_none=True)}
        for f in with_rooms
    ]  # fmt: skip
    move_ms, moved = best(lambda: move_building(plain, "b", 5, 0, 90))
    # A synthetic plan of double lines: the grid's walls as their two faces.
    lines: list[tuple[str, dict[str, Any]]] = []
    size = ROOM * N
    for i in range(N + 1):
        x = ROOM * i
        for k, offset in enumerate((-0.05, 0.05)):
            lines.append(
                (
                    f"v{i}-{k}",
                    {"type": "LineString", "coordinates": [[x + offset, 0], [x + offset, size]]},
                )
            )
            lines.append(
                (
                    f"h{i}-{k}",
                    {"type": "LineString", "coordinates": [[0, x + offset], [size, x + offset]]},
                )
            )
    double_ms, walls = best(lambda: double_line_walls(lines))
    print(json.dumps({
        "runs": runs, "joins_ms": round(joins_ms), "rooms": len(found.rooms),
        "rooms_first_ms": round(first_ms), "rooms_again_ms": round(again_ms),
        "kept": len(ids(again.rooms) & ids(found.rooms)),
        "labels_ms": round(labels_ms), "moved": len(moved), "move_ms": round(move_ms),
        "lines": len(lines), "double_walls": len(walls.walls), "double_ms": round(double_ms),
    }, indent=1))  # fmt: skip


if __name__ == "__main__":
    main()
