"""The English of what the draft's checks find (`Issue.phrase`), by key: clients write the
same sentences in the person's language from `contracts/phrases.json` (ADR-0074).

A primitive's kind (`kind`, `solidKind`) is a value, as the English writes it (`sectional
door`): kinds are open, a generator of another distribution makes its own."""

from typing import Final

from floormesh.core.phrases import Phrasebook

CHECKS: Final = Phrasebook(
    {
        "check.zonesOverlap": "zones {a} and {b} overlap ({area:.1f} m²)",
        "check.outsideFloor": "{kind} {id} is not on the floor",
        "check.lowHeadroom": (
            "{headroom:.2f} m of headroom under {kind} {id} (less than {least:.2f} m)"
        ),
        "check.fixtureInside": "fixture {fixture} is inside {kind} {solid}",
        "check.solidsOverlap.racks": "racks {a} and {b} overlap ({area:.1f} m²)",
        "check.solidsOverlap.intoSolid": "rack {rack} goes into {kind} {solid} ({area:.1f} m²)",
        # Doors and windows (ADR-0022).
        "check.openingNoWall": "{kind} {opening} is in no wall",
        "check.openingTooWide": (
            "{kind} {opening} is {width:.2f} m wide, but its wall only {covered:.2f} m there"
        ),
        "check.openingsOverlap": "{a} and {b} overlap",
        "check.openingIdTaken": (
            "opening {opening!r} is on {n} floors ({floors}): only the one on {first} is live, "
            "give the others ids of their own"
        ),
        # Walkways and amenities (ADR-0028).
        "check.walkwaysApart.parts": "the walkable area is in {n} parts nothing connects",
        "check.walkwaysApart.unreached": (
            "the walkable area is in {n} parts nothing connects: {walkways} cannot be reached "
            "from the rest"
        ),
        "check.amenityUnreachable.noWayIn": "{kind} {amenity}: people cannot get in",
        "check.amenityUnreachable.apart": "{kind} {amenity}: it is apart from the rest",
        # Location codes (ADR-0040).
        "check.codeTaken.slots": (
            "location code {code!r} is given to {n} slots ({slots}): codes must be unique in a map"
        ),
        "check.codeTaken.more": "{n} more location codes are given to more than one slot",
        # Buildings drawn by their walls (ADR-0062).
        "check.roomTiny": "room {room} is {area:.2f} m², smaller than {least:g} m²",
        "check.roomNoDoor": "room {room} has no door, nor opens into another room",
        "check.wallOverlap": "wall {wall} is drawn on another wall over {length:.2f} m",
        "check.openingAtCorner": "{kind} {opening} is {distance:.0f} cm from a corner of its wall",
        "check.buildingOpen": "building {building}: its walls close no ring",
        # Stairs, ramps and elevators (ADR-0064).
        "check.stairsSteep.plain": (
            "stairs {stairs} are too steep: risers of {riser:.1f} cm on treads of {going:.1f} cm"
        ),
        "check.stairsSteep.withLine": (
            "stairs {stairs} are too steep: risers of {riser:.1f} cm on treads of {going:.1f} cm"
            "; a line of {length:.2f} m would"
        ),
        "check.stairsLong": (
            "stairs {stairs} have a flight of {risers} risers in a row, more than {most:.0f} "
            "without a landing"
        ),
        "check.rampSteep.plain": (
            "ramp {ramp} is too steep: {slope:.1f} % where {most:.0f} % is the most"
        ),
        "check.rampSteep.withLine": (
            "ramp {ramp} is too steep: {slope:.1f} % where {most:.0f} % is the most; a line of "
            "{length:.2f} m would do"
        ),
        "check.landingBlocked.stepOn.offFloor": (
            "{kind} {vertical}: where one steps on is not on the floor"
        ),
        "check.landingBlocked.stepOn.blocked": (
            "{kind} {vertical}: where one steps on is blocked by {solidKind} {solid}"
        ),
        "check.landingBlocked.stepOff.offFloor": (
            "{kind} {vertical}: where one steps off is not on the floor"
        ),
        "check.landingBlocked.stepOff.blocked": (
            "{kind} {vertical}: where one steps off is blocked by {solidKind} {solid}"
        ),
        "check.elevatorNoDoor.noDoor": (
            "elevator {elevator} serves {floor} but has no landing door on it"
        ),
        "check.elevatorNoDoor.waiting.offFloor": (
            "elevator {elevator}: where one waits at its landing door is not on the floor"
        ),
        "check.elevatorNoDoor.waiting.blocked": (
            "elevator {elevator}: where one waits at its landing door is blocked by "
            "{solidKind} {solid}"
        ),
        "check.floorUnreachable": (
            "no stairs, ramp or elevator joins floor {floor} to {ground}: nobody walks there "
            "from the other floors"
        ),
        "check.floorNoWayOut": (
            "from floor {floor}, {ground} is reached by elevator only: no way out on foot, as "
            "in an evacuation"
        ),
        # Vehicles between floors and on their lanes (ADR-0066). `why` is the list of each
        # vehicle's reason (`check.vehicleNotIn.…`).
        "check.vehicleNotIn.door": "{vehicle} needs a door {width:.2f} m wide, {door:.2f} m",
        "check.vehicleNotIn.anyway": "{vehicle} does not fit",
        "check.vehicleNotIn.car": (
            "{vehicle} needs {length:.2f} by {width:.2f} m of car, {depth:.2f} by {across:.2f} m"
        ),
        "check.elevatorTooSmall.goods": (
            "elevator {elevator} is for goods, but no vehicle gets into it: {why}"
        ),
        "check.elevatorTooSmall.both": (
            "elevator {elevator} is for people and goods, but no vehicle gets into it: {why}; "
            "one for people only says `for: people`"
        ),
        "check.floorUnreachableBy": (
            "no ramp or elevator {vehicle} takes joins floor {floor} to {ground}: it cannot "
            "reach its lanes there ({lanes})"
        ),
        "check.laneTooNarrow": (
            "lane {lane} narrows to {narrowest:.2f} m near ({x:.1f}, {y:.1f}): {vehicle} needs "
            "{need:.2f} m, {width:.2f} m and {margin:.2f} m each side"
        ),
        # Ids other published maps use (the map service's).
        "check.floorTaken": (
            "floor {floor!r} is already used by the published map {map!r}: floor ids must be "
            "unique across maps"
        ),
        "check.zoneTaken": (
            "zone {zone!r} is already used by the published map {map!r}: zone ids must be "
            "unique across maps"
        ),
        # Views that would lose zones or floors the draft no longer has.
        "check.viewZoneGone.replaced": (
            "view {title!r} ({view}) shows what is in zone {zone!r}, which the draft no longer "
            "has: {instead!r} covers most of it now"
        ),
        "check.viewZoneGone.replacedNamed": (
            "view {title!r} ({view}) shows what is in zone {zone!r}, which the draft no longer "
            "has: {instead!r} ({name}) covers most of it now"
        ),
        "check.viewZoneGone.notReplaced": (
            "view {title!r} ({view}) shows what is in zone {zone!r}, which the draft no longer "
            "has: no {type} zone takes its place"
        ),
        "check.viewZoneGone.unreadOne": (
            "{n} view you cannot read show what is in zones the draft no longer has: ask who "
            "edits them to look"
        ),
        "check.viewZoneGone.unreadMany": (
            "{n} views you cannot read show what is in zones the draft no longer has: ask who "
            "edits them to look"
        ),
        "check.viewFloorGone.listed": (
            "view {title!r} ({view}) shows floor {floor!r}, which the draft no longer has: take "
            "it out of the floors the view lists"
        ),
        "check.viewFloorGone.notListed": (
            "view {title!r} ({view}) shows floor {floor!r}, which the draft no longer has"
        ),
        "check.viewFloorGone.unreadOne": (
            "{n} view you cannot read show floors the draft no longer has: ask who edits them "
            "to look"
        ),
        "check.viewFloorGone.unreadMany": (
            "{n} views you cannot read show floors the draft no longer has: ask who edits them "
            "to look"
        ),
    }
)
