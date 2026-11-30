"""Stairs, ramps and elevators (ADR-0064), on the floor they start from.

Each is drawn as the area it takes up (`floormesh.mapping.verticals.footprint`), with the
floors it joins: `to`, the floor it reaches, and `floors`, those it goes through on the
way; an elevator's `serves`, the floors one gets on or off at, who it is `for` (people,
goods or both) and how many people its car carries (`capacity`, ADR-0066). The build cuts
the floors above where it goes through (`floormesh.mapping.verticals.on_floor`). Those of a
drawing join no floor, and say so (`unreached`): the floors' sketches alone say which they
join, so one converts them.
"""

from collections.abc import Mapping, Sequence
from typing import ClassVar, Final

import shapely

from floormesh.core.phrases import Said, Warned
from floormesh.core.types import Color
from floormesh.mapping.generators import GeneratorContext, GeneratorParams, number, outline
from floormesh.mapping.generators.phrases import WARNINGS
from floormesh.mapping.primitives import PolygonPrimitive, Primitive, Style
from floormesh.mapping.shapes import Shape
from floormesh.mapping.verticals import (
    SIDES,
    WIDTHS,
    VerticalKind,
    elevator_said,
    flight_said,
    footprint,
)

VERTICAL_ORDER: Final = 15
"""Above zones (10), below racks (20) in 2D."""


class VerticalParams(GeneratorParams):
    color: Color = "#d9d4ca"
    stroke: Color = "#5d6773"


class RampParams(VerticalParams):
    color: Color = "#d6d9cf"


class ElevatorParams(VerticalParams):
    color: Color = "#cfd6de"


class _VerticalGenerator:
    kind: ClassVar[VerticalKind]
    params_model: ClassVar[type[VerticalParams]]

    def generate(
        self, shapes: Sequence[Shape], params: VerticalParams, context: GeneratorContext
    ) -> list[Primitive]:
        result: list[Primitive] = []
        for shape in shapes:
            own = shape.properties
            area, problem = footprint(shape, self.kind)
            if area is None:
                context.warn(_said(problem) if problem else f"a {self.kind} was skipped")
                continue
            pid = context.new_id(own.get("id"))
            properties: dict[str, object] = {}
            if self.kind == "elevator":
                properties |= _elevator_said(pid, own, area, context)
            if self.kind != "elevator":
                width = number(own.get("width"), WIDTHS[self.kind])
                properties["width"] = width if width > 0 else WIDTHS[self.kind]
                side = own.get("side", "axis")
                properties["side"] = side if side in SIDES else "axis"
            vertical = context.verticals.get(id(shape))
            unreached = (
                WARNINGS.say("build.vertical.fromDrawing", kind=self.kind, vertical=pid)
                if vertical is None
                else vertical.problem
            )
            if unreached is not None:
                properties["unreached"] = unreached.text
                properties["unreached_phrase"] = unreached.phrase.model_dump(mode="json")
            elif vertical is not None:
                properties["to"] = vertical.top
                properties["floors"] = list(vertical.floors)
                if self.kind == "elevator":
                    properties["serves"] = list(vertical.serves)
                if self.kind != "elevator":
                    drawn, said = flight_said(vertical)
                    properties |= drawn
                    for warning in said:
                        context.warn(warning)
            if vertical is not None and vertical.ends is not None:
                properties["step_on"] = list(vertical.ends[0])
            shell, holes = outline(area)
            result.append(
                PolygonPrimitive(
                    id=pid,
                    floor=context.floor,
                    layer=context.layer,
                    kind=self.kind,
                    shape=shell,
                    holes=holes,
                    properties=properties,  # type: ignore[arg-type]
                    style=Style(fill=params.color, stroke=params.stroke, stroke_width=0.03),
                    draw_order=VERTICAL_ORDER,
                )
            )
        return result


def _elevator_said(
    pid: str, own: Mapping[str, object], area: shapely.Polygon, context: GeneratorContext
) -> dict[str, object]:
    """Who an elevator is for and how many people its car carries (ADR-0066), what it says
    of them that is ignored warned of."""
    use, count, problems = elevator_said(own, area, pid)
    for problem in problems:
        context.warn(problem)
    return {"for": use, "capacity": count}


def _said(problem: Warned) -> Said | str:
    """Why a shape takes up no area (`footprint`), with its phrase."""
    return Said(str(problem), problem.phrase) if problem.phrase is not None else problem


class StairsGenerator(_VerticalGenerator):
    """Stairs from a floor to one above, along their walking line, 1.2 m wide by default."""

    kind: ClassVar[VerticalKind] = "stairs"
    params_model: ClassVar = VerticalParams


class RampGenerator(_VerticalGenerator):
    """Ramps from a floor to one above, along their line, 1.5 m wide by default."""

    kind: ClassVar[VerticalKind] = "ramp"
    params_model: ClassVar = RampParams


class ElevatorGenerator(_VerticalGenerator):
    """Elevators: a shaft through the floors it joins, drawn by its outline."""

    kind: ClassVar[VerticalKind] = "elevator"
    params_model: ClassVar = ElevatorParams
