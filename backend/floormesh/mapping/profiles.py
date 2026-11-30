"""How people and vehicles get about a map (iteration 21, ADR-0066): the built-in profiles,
the map's own over them (`SiteManifest.profiles`), and what each may take between floors.

- **Stairs**: people, unless their profile says not (`wheelchair`); vehicles never.
- **Ramps**: no steeper than the profile climbs (`steepest`), and for a vehicle wide enough
  for it and its margin on each side.
- **Elevators**: one `for` people takes people, one `for` goods takes vehicles, one `for`
  both takes either (the default). A vehicle needs its length and width, with its margin on
  each side, inside the car, and its width with its margin through the door. A car carries
  one vehicle a ride, or as many people as its `capacity`: one each `PERSON_AREA` of its
  floor when it does not say.
"""

import math
from collections.abc import Iterable, Mapping
from typing import Final, Literal

from floormesh.mapping.manifest import Profile, SiteManifest
from floormesh.mapping.stairs import SLOPE_MAX

type ElevatorUse = Literal["people", "goods", "both"]

ELEVATOR_USES: Final[tuple[ElevatorUse, ...]] = ("people", "goods", "both")

PERSON_AREA: Final = 0.2
"""Square metres of a car's floor a person takes: its capacity when it does not say."""

BUILT_IN: Final = (
    Profile(id="person", name="Person", kind="person"),
    Profile(id="wheelchair", name="Wheelchair", kind="person", stairs=False, max_slope=SLOPE_MAX),
)
"""People who walk, and those who cannot take steps (`avoid: [stairs]`, ADR-0065): both
on people's grid, the second up and down ramps no steeper than 8 %."""

TOLERANCE: Final = 1e-6
"""Metres (or a slope) a profile may be over and still fit: what rounding leaves."""


def profiles(manifest: SiteManifest | None = None) -> Mapping[str, Profile]:
    """The profiles a map has: the built-in ones, and its own over them."""
    found = {profile.id: profile for profile in BUILT_IN}
    if manifest is not None:
        found.update((profile.id, profile) for profile in manifest.profiles)
    return found


def vehicles(manifest: SiteManifest | None) -> tuple[Profile, ...]:
    """The map's vehicles: none unless it says (the checks for vehicles look only then)."""
    return tuple(p for p in profiles(manifest).values() if p.kind == "vehicle")


def rides(profile: Profile, use: object) -> bool:
    """Whether an elevator `for` this use takes it."""
    use = use if use in ELEVATOR_USES else "both"
    return use == "both" or use == ("people" if profile.kind == "person" else "goods")


def fits(profile: Profile, car: tuple[float, float], door: float | None) -> bool:
    """Whether it gets into a car `car` deep (front to back) and wide, through a door that
    wide (`None`: no door to go through). People always do."""
    if profile.kind == "person" or profile.width is None or profile.length is None:
        return True
    side = 2 * profile.margin
    depth, width = car
    return (
        profile.length + side <= depth + TOLERANCE
        and profile.width + side <= width + TOLERANCE
        and (door is None or profile.width + side <= door + TOLERANCE)
    )


type Refusal = Literal["stairs", "steep", "narrow", "people", "goods", "car", "door"]
"""Why someone or something does not take a stairs, a ramp or an elevator: it takes no
stairs; a ramp too steep, or too narrow; an elevator for people (a vehicle) or for goods (a
person); its car too small, or a landing door too narrow."""


def refusal(
    profile: Profile,
    kind: str,
    *,
    slope: float | None = None,
    width: float | None = None,
    use: object = "both",
    cars: Iterable[tuple[tuple[float, float] | None, float | None]] = (),
) -> Refusal | None:
    """Why someone or something of this profile does not take a stairs, a ramp (`slope`,
    `width`) or an elevator (`use`, and its car seen from each landing with that landing's
    door, `cars`); `None`: it does."""
    if kind == "stairs":
        return None if profile.takes_stairs else "stairs"
    if kind == "ramp":
        steepest = profile.steepest
        if steepest is not None and (slope or 0.0) > steepest + TOLERANCE:
            return "steep"
        return None if takes_ramp(profile, slope or 0.0, width or math.inf) else "narrow"
    if not rides(profile, use):
        return "people" if use == "people" else "goods"
    for cabin, door in cars:
        if cabin is not None and not fits(profile, cabin, None):
            return "car"
        if cabin is not None and not fits(profile, cabin, door):
            return "door"
    return None


def takes_ramp(profile: Profile, slope: float, width: float) -> bool:
    """Whether it goes up and down a ramp that steep (a fraction) and that wide."""
    steepest = profile.steepest
    if steepest is not None and slope > steepest + TOLERANCE:
        return False
    if profile.kind == "person" or profile.width is None:
        return True
    return profile.width + 2 * profile.margin <= width + TOLERANCE


def capacity(area: float) -> int:
    """How many people a car with this much floor carries: one each `PERSON_AREA`, at
    least one."""
    return max(1, math.floor(area / PERSON_AREA + TOLERANCE))
