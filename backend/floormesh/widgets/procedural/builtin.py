"""The procedural models FloorMesh ships with (entry points in `pyproject.toml`)."""

import math
from collections.abc import Sequence
from typing import Annotated, ClassVar, Final, Literal

import numpy as np
import trimesh
from numpy.typing import ArrayLike
from pydantic import Field, NonNegativeFloat, PositiveFloat

from floormesh.widgets.models import Slots
from floormesh.widgets.procedural import MeshParams, Piece

type Size = tuple[PositiveFloat, PositiveFloat, PositiveFloat]

COLORS: Final = {
    "body": "#d8a31a",
    "beacon": "#f2c230",
    "battery": "#2f9e6e",
    "fork": "#5d6773",
}
DARK: Final = "#2b2f36"
LIGHT: Final = "#e9ecef"
SECTIONS: Final = 24
"""Sides of round things: enough to look round, few enough to stay small."""


def box(extents: Sequence[float], centre: Sequence[float]) -> trimesh.Trimesh:
    """A box of these extents (x, y, z) around this centre."""
    mesh: trimesh.Trimesh = trimesh.creation.box(extents=extents)
    mesh.apply_translation(centre)
    return mesh


def cylinder(radius: float, start: ArrayLike, end: ArrayLike) -> trimesh.Trimesh:
    """A cylinder of this radius from one point to another."""
    mesh: trimesh.Trimesh = trimesh.creation.cylinder(
        radius=radius, segment=[np.asarray(start), np.asarray(end)], sections=SECTIONS
    )
    return mesh


def ring(inner: float, outer: float, start: ArrayLike, end: ArrayLike) -> trimesh.Trimesh:
    """A flat ring (a tube of these radii) from one point to another."""
    mesh: trimesh.Trimesh = trimesh.creation.annulus(
        r_min=inner, r_max=outer, segment=[np.asarray(start), np.asarray(end)], sections=SECTIONS
    )
    return mesh


def sphere(radius: float, centre: Sequence[float]) -> trimesh.Trimesh:
    mesh: trimesh.Trimesh = trimesh.creation.icosphere(subdivisions=2, radius=radius)
    mesh.apply_translation(centre)
    return mesh


class BoxParams(MeshParams):
    size: Size = Field(default=(1.0, 1.0, 1.0))
    """Length (along the front), width and height, in metres."""


class BoxGenerator:
    """A box standing on the floor: one part, `body`."""

    title: ClassVar[str] = "Box"
    parts: ClassVar[tuple[str, ...]] = ("body",)
    params_model: ClassVar = BoxParams

    def build(self, params: BoxParams) -> list[Piece]:
        length, width, height = params.size
        return [Piece(box((length, width, height), (0, 0, height / 2)), COLORS["body"], "body")]


class AgvBoxGenerator:
    """A vehicle: a body, a beacon on top at the back, a battery pack on its side and
    forks in front (parts `body`, `beacon`, `battery`, `fork`)."""

    title: ClassVar[str] = "Vehicle with forks"
    parts: ClassVar[tuple[str, ...]] = ("body", "beacon", "battery", "fork")
    params_model: ClassVar = BoxParams

    def build(self, params: BoxParams) -> list[Piece]:
        length, width, height = params.size
        body = height * 0.8
        return [
            Piece(
                box((length * 0.8, width, body), (-length * 0.1, 0, body / 2)),
                COLORS["body"],
                "body",
            ),
            Piece(
                box((0.12, 0.12, height * 0.2), (-length * 0.4, 0, body + height * 0.1)),
                COLORS["beacon"],
                "beacon",
            ),
            Piece(
                box(
                    (length * 0.25, 0.02, body * 0.4), (-length * 0.2, width / 2 + 0.01, body * 0.5)
                ),
                COLORS["battery"],
                "battery",
            ),
            Piece(
                box((length * 0.3, width * 0.8, 0.05), (length * 0.35, 0, 0.1)),
                COLORS["fork"],
                "fork",
            ),
        ]


# --- the demo's devices ------------------------------------------------------------------


class AccessPointParams(MeshParams):
    diameter: PositiveFloat = 0.35
    """Across its round cover, in metres."""

    thickness: PositiveFloat = 0.06
    height: NonNegativeFloat = 0.0
    """How high above the entity's position it is mounted (its centre on a wall)."""

    mount: Literal["flat", "wall"] = "flat"
    """Flat (on a ceiling or a desk, facing up) or on a wall (facing its front)."""


class AccessPointGenerator:
    """A WiFi access point: a round cover with a ring of light around its face (parts
    `body`, `ring`), flat or on a wall."""

    title: ClassVar[str] = "Access point"
    parts: ClassVar[tuple[str, ...]] = ("body", "ring")
    params_model: ClassVar = AccessPointParams

    def build(self, params: AccessPointParams) -> list[Piece]:
        r, t, h = params.diameter / 2, params.thickness, params.height
        if params.mount == "flat":
            axis = np.array([0.0, 0.0, 1.0])
            base = np.array([0.0, 0.0, h])
        else:  # on a wall behind it, its face towards +x
            axis = np.array([1.0, 0.0, 0.0])
            base = np.array([0.0, 0.0, max(h, r)])
        face = base + axis * t
        return [
            Piece(cylinder(r, base, face), LIGHT, "body"),
            Piece(ring(r * 0.62, r * 0.78, face, face + axis * 0.004), "#378add", "ring"),
            Piece(cylinder(r * 0.2, face, face + axis * 0.003), DARK),
        ]


class RackUnitParams(MeshParams):
    units: Annotated[int, Field(ge=1, le=16)] = 1
    """Rack units (44.45 mm each) it is high."""

    depth: PositiveFloat = 0.3
    width: PositiveFloat = 0.44
    """Its body's width: 0.44 m in a 19-inch rack."""

    ports: Annotated[int, Field(ge=0, le=96)] = 24
    """Ports on its front."""


UNIT: Final = 0.04445
"""A rack unit, in metres."""


class RackUnitGenerator:
    """A 19-inch device (a switch, a patch panel, a server), `units` high: a body, ports
    on its front and a row of lights (parts `body`, `status`). Its front is `+x`."""

    title: ClassVar[str] = "19-inch device"
    parts: ClassVar[tuple[str, ...]] = ("body", "status")
    params_model: ClassVar = RackUnitParams

    def build(self, params: RackUnitParams) -> list[Piece]:
        height = params.units * UNIT
        d, w = params.depth, params.width
        pieces = [Piece(box((d, w, height), (0, 0, height / 2)), "#4a515b", "body")]
        front = d / 2
        columns = max(1, math.ceil(params.ports / 2)) if params.ports else 0
        pitch = (w * 0.8) / max(columns, 1)
        for i in range(columns):
            y = -w * 0.4 + pitch * (i + 0.5)
            for row in range(min(2, params.ports - i * 2)):
                z = UNIT * (0.3 + 0.35 * row)  # in its lowest unit
                pieces.append(Piece(box((0.004, pitch * 0.7, UNIT * 0.25), (front, y, z)), DARK))
        pieces.append(
            Piece(
                box((0.004, w * 0.08, UNIT * 0.15), (front, w * 0.44, height - UNIT * 0.3)),
                "#2f9e6e",
                "status",
            )
        )
        return pieces


class SensorParams(MeshParams):
    size: Size = (0.12, 0.08, 0.05)
    """Length (its front is `+x`), width and height, in metres."""

    height: NonNegativeFloat = 0.0
    """How high above the entity's position it is mounted."""


class SensorGenerator:
    """A small sensor box with a light on its front (parts `body`, `led`)."""

    title: ClassVar[str] = "Sensor"
    parts: ClassVar[tuple[str, ...]] = ("body", "led")
    params_model: ClassVar = SensorParams

    def build(self, params: SensorParams) -> list[Piece]:
        length, width, h = params.size
        z = params.height
        led = min(width, h) * 0.2
        return [
            Piece(box((length, width, h), (0, 0, z + h / 2)), LIGHT, "body"),
            Piece(
                cylinder(led, (length / 2, 0, z + h * 0.6), (length / 2 + 0.004, 0, z + h * 0.6)),
                "#2f9e6e",
                "led",
            ),
        ]


class CylinderParams(MeshParams):
    diameter: PositiveFloat = 0.16
    height: PositiveFloat = 0.55
    band: bool = True
    """A band near the top (the part `band`)."""


class CylinderGenerator:
    """An upright cylinder with a cap and a band near its top (parts `body`, `band`): an
    extinguisher, a bottle, a bollard."""

    title: ClassVar[str] = "Cylinder"
    parts: ClassVar[tuple[str, ...]] = ("body", "band")
    params_model: ClassVar = CylinderParams

    def build(self, params: CylinderParams) -> list[Piece]:
        r, h = params.diameter / 2, params.height
        pieces = [
            Piece(cylinder(r, (0, 0, 0), (0, 0, h * 0.9)), "#c0392b", "body"),
            Piece(cylinder(r * 0.45, (0, 0, h * 0.9), (0, 0, h)), DARK),
        ]
        if params.band:
            pieces.append(
                Piece(cylinder(r * 1.02, (0, 0, h * 0.62), (0, 0, h * 0.72)), LIGHT, "band")
            )
        return pieces


class CartParams(MeshParams):
    size: tuple[PositiveFloat, PositiveFloat] = (1.2, 0.8)
    """Length (its handle at the back, `-x`) and width of the deck, in metres."""

    deck: PositiveFloat = 0.3
    """Height of the deck."""

    handle: NonNegativeFloat = 1.0
    """Height of the handle; 0 for none."""

    load: NonNegativeFloat = 0.5
    """Height of the load on the deck (the part `load`); 0 for none."""


class CartGenerator:
    """A cart: a deck on four wheels, a handle at the back and its load (parts `body`,
    `load`)."""

    title: ClassVar[str] = "Cart"
    parts: ClassVar[tuple[str, ...]] = ("body", "load")
    params_model: ClassVar = CartParams

    def build(self, params: CartParams) -> list[Piece]:
        length, width = params.size
        deck = params.deck
        wheel = min(0.08, deck / 3)
        pieces = [Piece(box((length, width, 0.04), (0, 0, deck - 0.02)), "#5d6773", "body")]
        for x in (-length / 2 + wheel * 1.5, length / 2 - wheel * 1.5):
            for y in (-width / 2 + wheel, width / 2 - wheel):
                pieces.append(
                    Piece(cylinder(wheel, (x, y - 0.02, wheel), (x, y + 0.02, wheel)), DARK)
                )
                pieces.append(
                    Piece(box((0.03, 0.03, deck - wheel), (x, y, (deck + wheel) / 2)), DARK)
                )
        if params.handle > deck:
            back = -length / 2 + 0.02
            for y in (-width / 2 + 0.03, width / 2 - 0.03):
                pieces.append(
                    Piece(
                        cylinder(0.015, (back, y, deck), (back, y, params.handle)),
                        "#5d6773",
                        "body",
                    )
                )
            pieces.append(
                Piece(
                    cylinder(
                        0.015,
                        (back, -width / 2 + 0.03, params.handle),
                        (back, width / 2 - 0.03, params.handle),
                    ),
                    "#5d6773",
                    "body",
                )
            )
        if params.load > 0:
            pieces.append(
                Piece(
                    box(
                        (length * 0.8, width * 0.85, params.load), (0.04, 0, deck + params.load / 2)
                    ),
                    "#c8a46b",
                    "load",
                )
            )
        return pieces


class PersonParams(MeshParams):
    height: Annotated[float, Field(gt=0.5, le=2.5)] = 1.75
    width: Annotated[float, Field(gt=0.1, le=1.0)] = 0.45
    """Across the shoulders."""


class PersonGenerator:
    """A person, facing `+x`: a body and a head (parts `body`, `head`), with a visor that
    shows where they look."""

    title: ClassVar[str] = "Person"
    parts: ClassVar[tuple[str, ...]] = ("body", "head")
    params_model: ClassVar = PersonParams

    def build(self, params: PersonParams) -> list[Piece]:
        h, w = params.height, params.width
        head = h * 0.075
        body: trimesh.Trimesh = trimesh.creation.capsule(
            height=max(h * 0.8 - w, 0.01), radius=w / 2, count=(16, 8)
        )
        tall = h * 0.8 / (body.bounds[1][2] - body.bounds[0][2])
        body.apply_transform(np.diag([0.55, 1.0, tall, 1.0]))  # thinner front to back
        body.apply_translation((0, 0, -body.bounds[0][2]))  # from the floor to 80 % of it
        top = h - head
        return [
            Piece(body, "#378add", "body"),
            Piece(sphere(head, (0, 0, top)), "#f1c9a5", "head"),
            Piece(
                box((head * 0.5, head * 1.2, head * 0.4), (head * 0.85, 0, top + head * 0.15)), DARK
            ),
        ]


class CameraParams(MeshParams):
    size: Size = (0.3, 0.15, 0.15)
    """Length of the housing (looking along `+x`), width and height, in metres."""

    height: NonNegativeFloat = 0.0
    """How high above its position it is mounted."""


class CameraGenerator:
    """A security camera: a housing and its lens, looking along `+x` (parts `body`,
    `lens`)."""

    title: ClassVar[str] = "Camera"
    parts: ClassVar[tuple[str, ...]] = ("body", "lens")
    params_model: ClassVar = CameraParams

    def build(self, params: CameraParams) -> list[Piece]:
        length, width, h = params.size
        z = params.height + h / 2
        lens = min(width, h) * 0.35
        return [
            Piece(box((length, width, h), (0, 0, z)), LIGHT, "body"),
            Piece(
                box((length * 0.25, width * 1.1, h * 0.12), (length * 0.05, 0, z + h * 0.56)),
                LIGHT,
                "body",
            ),
            Piece(cylinder(lens, (length / 2, 0, z), (length / 2 + 0.02, 0, z)), DARK, "lens"),
        ]


class CabinetParams(MeshParams):
    units: Annotated[int, Field(ge=4, le=52)] = 42
    """Rack units (44.45 mm each) inside: they make its height."""

    width: PositiveFloat = 0.6
    depth: PositiveFloat = 0.8
    """Front to back (its thickness), in metres."""

    mount: Literal["floor", "wall"] = "floor"
    """On the floor (on a plinth), or hung on a wall behind it."""

    base_z: NonNegativeFloat = 0.0
    """How high its bottom is: a wall cabinet hangs, e.g. 1.6 m up."""

    glass: bool = True
    """A glass door (its frame only, so that what is inside shows); a solid one otherwise."""


PLINTH: Final = 0.1
ROOF: Final = 0.04
PANEL: Final = 0.02
RAIL_INSET: Final = 0.08
"""How far behind the front the 19-inch rails stand, in metres."""

RAIL_SPACING: Final = 0.465
"""Between the rails' centres (19-inch)."""


def _interior(params: CabinetParams) -> tuple[float, float]:
    """The bottom of the first unit, and the height of the units."""
    bottom = params.base_z + (PLINTH if params.mount == "floor" else PANEL)
    return bottom, params.units * UNIT


class CabinetGenerator:
    """A 19-inch network cabinet, as high as its units, on the floor or hung on a wall: a
    frame and its door (parts `body`, `door`). The devices inside it, with a `slot`, are
    drawn at their units."""

    title: ClassVar[str] = "19-inch cabinet"
    parts: ClassVar[tuple[str, ...]] = ("body", "door")
    params_model: ClassVar = CabinetParams

    def build(self, params: CabinetParams) -> list[Piece]:
        d, w = params.depth, params.width
        bottom, height = _interior(params)
        top = bottom + height
        mid = (bottom + top) / 2
        shell = "#4a515b"
        pieces = [
            Piece(box((d, PANEL, height), (0, -w / 2 + PANEL / 2, mid)), shell, "body"),
            Piece(box((d, PANEL, height), (0, w / 2 - PANEL / 2, mid)), shell, "body"),
            Piece(box((PANEL, w, height), (-d / 2 + PANEL / 2, 0, mid)), shell, "body"),
            Piece(box((d, w, ROOF), (0, 0, top + ROOF / 2)), shell, "body"),
            Piece(box((d, w, PANEL), (0, 0, bottom - PANEL / 2)), shell, "body"),
        ]
        if params.mount == "floor":
            pieces.append(
                Piece(
                    box(
                        (d * 0.95, w * 0.95, PLINTH - PANEL),
                        (0, 0, params.base_z + (PLINTH - PANEL) / 2),
                    ),
                    DARK,
                )
            )
        rail = d / 2 - RAIL_INSET
        for y in (-RAIL_SPACING / 2, RAIL_SPACING / 2):
            pieces.append(Piece(box((PANEL, PANEL, height), (rail, y, mid)), DARK))
        front = d / 2 - PANEL / 2
        if params.glass:
            frame = 0.03
            pieces += [
                Piece(
                    box((PANEL, frame, height), (front, -w / 2 + frame / 2, mid)), "#6c757d", "door"
                ),
                Piece(
                    box((PANEL, frame, height), (front, w / 2 - frame / 2, mid)), "#6c757d", "door"
                ),
                Piece(box((PANEL, w, frame), (front, 0, top - frame / 2)), "#6c757d", "door"),
                Piece(box((PANEL, w, frame), (front, 0, bottom + frame / 2)), "#6c757d", "door"),
            ]
        else:
            pieces.append(Piece(box((PANEL, w, height), (front, 0, mid)), "#6c757d", "door"))
        return pieces

    def slots(self, params: CabinetParams) -> Slots:
        bottom, _ = _interior(params)
        return Slots(
            origin=(params.depth / 2 - RAIL_INSET + PANEL / 2, 0.0, bottom),
            pitch=UNIT,
            count=params.units,
        )


class WorkbenchParams(MeshParams):
    size: tuple[PositiveFloat, PositiveFloat] = (1.6, 0.8)
    """Length and depth of the top (the operator stands at its front, `-y`), in metres."""

    height: PositiveFloat = 0.9
    """Height of the top."""

    terminal: bool = True
    """A terminal on a pole at the back, its screen the part `screen`."""

    light: bool = True
    """A stack light at the back corner, the part `light`."""


class WorkbenchGenerator:
    """A workbench (ADR-0025): a top on four legs, a shelf, a terminal whose screen and a
    stack light whose lamp the widget colours by state (parts `body`, `screen`, `light`)."""

    title: ClassVar[str] = "Workbench"
    parts: ClassVar[tuple[str, ...]] = ("body", "screen", "light")
    params_model: ClassVar = WorkbenchParams

    def build(self, params: WorkbenchParams) -> list[Piece]:
        length, depth = params.size
        top = params.height
        leg = 0.04
        pieces = [
            Piece(box((length, depth, 0.04), (0, 0, top - 0.02)), "#b9a27a", "body"),
            Piece(box((length - 0.1, depth - 0.1, 0.02), (0, 0, 0.25)), "#8a8f96", "body"),
        ]
        for x in (-length / 2 + leg, length / 2 - leg):
            for y in (-depth / 2 + leg, depth / 2 - leg):
                pieces.append(Piece(box((leg, leg, top - 0.04), (x, y, (top - 0.04) / 2)), DARK))
        back = depth / 2 - 0.05
        if params.terminal:
            pole = top + 0.45
            pieces.append(Piece(cylinder(0.02, (0, back, top), (0, back, pole)), DARK))
            pieces.append(Piece(box((0.34, 0.04, 0.24), (0, back - 0.03, pole)), DARK))
            pieces.append(
                Piece(box((0.30, 0.01, 0.20), (0, back - 0.055, pole)), "#3b7dd8", "screen")
            )
        if params.light:
            x = length / 2 - 0.08
            pieces.append(Piece(cylinder(0.015, (x, back, top), (x, back, top + 0.6)), DARK))
            pieces.append(
                Piece(
                    cylinder(0.045, (x, back, top + 0.6), (x, back, top + 0.75)), "#2f9e6e", "light"
                )
            )
        return pieces


class TerminalParams(MeshParams):
    height: PositiveFloat = 1.2
    """Height of the screen's middle; the terminal stands on a pedestal."""

    pedestal: bool = True
    """On a pedestal; without one, it hangs on a wall at `height`."""


class TerminalGenerator:
    """A terminal: a time clock or a badge reader (ADR-0025), its screen, its badge pad and
    its light the parts `screen`, `pad` and `light`; facing `-y`."""

    title: ClassVar[str] = "Terminal"
    parts: ClassVar[tuple[str, ...]] = ("body", "screen", "pad", "light")
    params_model: ClassVar = TerminalParams

    def build(self, params: TerminalParams) -> list[Piece]:
        middle = params.height
        pieces = [Piece(box((0.22, 0.08, 0.34), (0, 0, middle)), "#3a4049", "body")]
        if params.pedestal:
            pieces.append(Piece(cylinder(0.03, (0, 0.02, 0), (0, 0.02, middle - 0.17)), DARK))
            pieces.append(Piece(box((0.3, 0.3, 0.03), (0, 0.02, 0.015)), DARK))
        pieces.append(
            Piece(box((0.16, 0.01, 0.12), (0, -0.045, middle + 0.07)), "#378add", "screen")
        )
        pieces.append(Piece(box((0.1, 0.01, 0.07), (0, -0.045, middle - 0.08)), "#5d6773", "pad"))
        pieces.append(Piece(sphere(0.018, (0.08, -0.045, middle + 0.15)), "#2f9e6e", "light"))
        return pieces


class SirenParams(MeshParams):
    height: NonNegativeFloat = 2.6
    """How high it hangs, on a wall (its back towards `+y`) or on a pole."""

    pole: bool = False
    """On a pole standing on the floor; otherwise on a wall."""


class SirenGenerator:
    """A siren and its beacon (ADR-0027): the horn's box `body`, the dome `beacon` on top."""

    title: ClassVar[str] = "Siren"
    parts: ClassVar[tuple[str, ...]] = ("body", "beacon")
    params_model: ClassVar = SirenParams

    def build(self, params: SirenParams) -> list[Piece]:
        z = params.height
        pieces = [
            Piece(box((0.2, 0.12, 0.16), (0, 0, z + 0.08)), "#3a4049", "body"),
            Piece(cylinder(0.05, (0, -0.06, z + 0.08), (0, -0.085, z + 0.08)), DARK, "body"),
            Piece(cylinder(0.07, (0, 0, z + 0.16), (0, 0, z + 0.2)), "#5d6773", "beacon"),
            Piece(sphere(0.07, (0, 0, z + 0.2)), "#5d6773", "beacon"),
        ]
        if params.pole:
            pieces.append(Piece(cylinder(0.03, (0, 0, 0), (0, 0, z)), DARK))
        else:
            pieces.append(Piece(box((0.24, 0.02, 0.2), (0, 0.07, z + 0.1)), DARK))
        return pieces


class ElevatorCarParams(MeshParams):
    size: Size = Field(default=(1.4, 1.1, 2.3))
    """Depth (front to back), width (along its door) and height, in metres: the server
    says them from its shaft (`attributes.car.size`, ADR-0064)."""

    door: PositiveFloat = 0.9
    """How wide its door is."""

    door_height: PositiveFloat = 2.1


CAR_WALL: Final = 0.04
CAR_LEAF: Final = 0.03


class ElevatorCarGenerator:
    """An elevator's car (ADR-0064), its door to the front: the car `body`, and its door's
    two leaves `door_left` and `door_right`, closed, which bindings slide apart (a car's
    `attributes.car.leaf`)."""

    title: ClassVar[str] = "Elevator car"
    parts: ClassVar[tuple[str, ...]] = ("body", "door_left", "door_right")
    params_model: ClassVar = ElevatorCarParams

    def build(self, params: ElevatorCarParams) -> list[Piece]:
        depth, width, height = params.size
        t = CAR_WALL
        door = min(params.door, width - 2 * t)
        head = min(params.door_height, height - 2 * t)
        jamb = (width - door) / 2
        front = depth / 2 - t / 2
        shell, inside = "#8c939c", "#c9ccd1"
        pieces = [
            Piece(box((depth, width, t), (0, 0, t / 2)), DARK, "body"),
            Piece(box((depth, width, t), (0, 0, height - t / 2)), shell, "body"),
            Piece(box((t, width, height), (-depth / 2 + t / 2, 0, height / 2)), inside, "body"),
            Piece(box((depth, t, height), (0, width / 2 - t / 2, height / 2)), inside, "body"),
            Piece(box((depth, t, height), (0, -width / 2 + t / 2, height / 2)), inside, "body"),
            Piece(box((t, door, height - head), (front, 0, (head + height) / 2)), shell, "body"),
        ]
        if jamb > 0:
            for side in (1, -1):
                pieces.append(
                    Piece(
                        box((t, jamb, height), (front, side * (door + jamb) / 2, height / 2)),
                        shell,
                        "body",
                    )
                )
        leaf = (CAR_LEAF, door / 2 + 0.01, head)
        x = depth / 2 - t - CAR_LEAF / 2
        pieces += [
            Piece(box(leaf, (x, door / 4, head / 2)), LIGHT, "door_left"),
            Piece(box(leaf, (x, -door / 4, head / 2)), LIGHT, "door_right"),
        ]
        return pieces
