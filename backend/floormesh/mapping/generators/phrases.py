"""The English of the warnings FloorMesh's own generators and builder give, by key: clients
write the same sentences in the person's language from `contracts/phrases.json`
(ADR-0074). A generator of another distribution warns in its own words, which stay as
they are.

`warning.<generator>.<what>`: what a generator warns of a layer (`GeneratorContext.warn`,
which names the layer, `layer`); `build.<what>`: what the build warns of a floor, naming
its layer itself when it has one.
"""

from typing import Final

from floormesh.core.phrases import Phrasebook
from floormesh.mapping.racks import CODE_PROBLEMS, PATTERN_PROBLEMS

_OF_A_RACK: Final = {
    "codesNeedBays": "codes need bays",
    "typeUnknown": "type {type!r} is neither pallet nor shelving",
    "settingIgnored": "{setting} {value!r} ignored",
    "numberingUnknown": "numbering {numbering!r} is not forward, reverse or serpentine",
    "notRectangle": "not a rectangle; its bays fill the rectangle around it",
    "codesBeyond": "{n} code(s) set by hand for bays it does not have (bay {bay} of {bays})",
    "tooManyBays": "more than {max} bays, cut to them",
    "codesNotList": CODE_PROBLEMS["codesNotList"],
    "codeNotSlot": CODE_PROBLEMS["codeNotSlot"],
}
"""What is said of a rack after its id (`warning.rack.…`), or after «a rack» when it has
none (`warning.rack.noId.…`)."""

_OF_A_LOCATION: Final = {
    "noCode": "a location needs a code (printable, at most {max})",
    "line": "a location is a point or an area, not a line",
    "oneArea": "one area per location; its other parts left out",
}
"""What is said of a location after its id, or after «a location» when it has none."""

WARNINGS: Final = Phrasebook(
    {
        "warning.floor.openLines": "{n} open line(s) ignored: a floor needs closed outlines",
        "warning.floor.colorInvalid": "invalid floor color {given!r}: using {color!r}",
        "warning.building.openLines": (
            "{n} open line(s) ignored: a building needs a closed outline"
        ),
        "warning.wall.storeyUnknown": (
            "{wall}: up to the floor above, which the manifest does not tell "
            "(the floor's height): {height:g} m high"
        ),
        "warning.wall.cutFlagsBoth": (
            "{wall}: never cut down and always low at once: never cut down"
        ),
        "warning.wall.sideOnOutline": "{wall}: side {side!r} ignored on an outline: on its axis",
        "warning.wall.sideOnLine": "{wall}: side {side!r} ignored on a line: on its axis",
        "warning.wall.bulgesIgnored": (
            "{wall}: bulges ignored, not one number a segment: drawn straight"
        ),
        "warning.wall.heightsIgnored": (
            "{wall}: heights ignored, not one a segment, each none or metres: "
            "{height:g} m high all along"
        ),
        "warning.wall.typeUnknown": "{wall}: wall type {type!r} unknown: the rule's values",
        "warning.wall.nothingLeft": "{wall}: drawn on walls that take its place: nothing is left",
        "warning.tray.points": "{n} point(s) ignored: trays are lines",
        **{f"warning.rack.{what}": f"{{rack}}: {text}" for what, text in _OF_A_RACK.items()},
        **{f"warning.rack.noId.{what}": f"a rack: {text}" for what, text in _OF_A_RACK.items()},
        **{
            f"warning.rack.{what}": f"{{rack}}: {text}"
            for what, text in CODE_PROBLEMS.items()
            if what not in _OF_A_RACK
        },
        **{
            f"warning.rack.{what}": f"{{rack}}: code_pattern: {text}"
            for what, text in PATTERN_PROBLEMS.items()
        },
        **{
            f"warning.location.{what}": f"{{location}}: {text}"
            for what, text in _OF_A_LOCATION.items()
        },
        **{
            f"warning.location.noId.{what}": f"a location: {text}"
            for what, text in _OF_A_LOCATION.items()
        },
        "warning.zone.ceilingInvalid": "room {room}: invalid ceiling {ceiling!r}: ignored",
        "warning.zone.typeInvalid": "invalid zone type {given!r}: using {type!r}",
        "warning.zone.levelInvalid": "invalid zone level {given!r}: using {level!r}",
        "warning.zone.levelInvalidNone": "invalid zone level {given!r}: using None",
        "warning.zone.openLines": "{n} open line(s) ignored: a zone needs a closed outline",
        "warning.fixture.scaleOutOfRange": "fixture scale {scale} out of range: using 1",
        "warning.fixture.notPoints": "{n} outline(s) or line(s) ignored: fixtures are points",
        "warning.fixture.noWidget": "{n} point(s) without a valid `widget` ignored",
        "warning.fixture.widgetsUnknown": (
            "unknown widget(s) {widgets}: clients draw the generic one"
        ),
        "warning.opening.sourcesNotList": (
            "an opening's sources must be a list or text like contact:ID, command:ID"
        ),
        "warning.opening.sourceSkipped": (
            "an opening's source {source!r} was skipped (role: contact, actuator, command)"
        ),
        "warning.opening.short": "an opening shorter than 5 cm was skipped",
        "warning.door.closedShape": "door openings are lines or points: a closed shape was skipped",
        "warning.gate.closedShape": "gate openings are lines or points: a closed shape was skipped",
        "warning.sectionalDoor.closedShape": (
            "sectional_door openings are lines or points: a closed shape was skipped"
        ),
        "warning.window.closedShape": (
            "window openings are lines or points: a closed shape was skipped"
        ),
        "warning.stairs.closedShape": (
            "a stairs is drawn by its walking line: a closed shape was skipped"
        ),
        "warning.stairs.short": "a stairs shorter than 5 cm was skipped",
        "warning.stairs.noGround": "a stairs that covers no ground was skipped",
        "warning.stairs.riserMaxIgnored": "stairs {stairs}: riser_max {value!r} ignored",
        "warning.stairs.noRoom": "stairs {stairs} have no room for a flight: drawn flat",
        "warning.ramp.closedShape": (
            "a ramp is drawn by its walking line: a closed shape was skipped"
        ),
        "warning.ramp.short": "a ramp shorter than 5 cm was skipped",
        "warning.ramp.noGround": "a ramp that covers no ground was skipped",
        "warning.ramp.maxSlopeIgnored": "ramp {ramp}: max_slope {value!r} ignored",
        "warning.ramp.noRoom": "ramp {ramp} has no room to slope: drawn flat",
        "warning.elevator.openLine": (
            "an elevator is drawn by its shaft's outline: an open line was skipped"
        ),
        "warning.elevator.emptyShaft": "an empty shaft",
        "warning.elevator.forIgnored": (
            "elevator {elevator}: for {use!r} ignored: people, goods or both"
        ),
        "warning.elevator.capacityIgnored": (
            "elevator {elevator}: capacity {capacity!r} ignored: a whole number of people"
        ),
        "build.suppressedMissing": "suppressed id(s) not found: {ids}",
        # Why stairs, a ramp or an elevator reach no floor (`unreached`, which the check
        # `vertical-floor-missing` says).
        "build.vertical.fromDrawing": (
            "{kind} {vertical} comes from a drawing and joins no floor: convert it "
            "(Convert to in the editor) to say the floor it reaches"
        ),
        "build.vertical.noFloorAbove": (
            "{kind} {vertical} reaches no floor: there is none above {floor}"
        ),
        "build.vertical.notAbove": (
            "{kind} {vertical} reaches {to!r}, which is not a floor above {floor}"
        ),
        "build.layer.noRule": "layer {layer!r} matches no rule: {n} shape(s) skipped",
        "build.layer.generatorUnknown": (
            "layer {layer!r}: unknown generator {generator!r}; available: {available}: "
            "{n} shape(s) skipped"
        ),
        "build.layer.generatorBroken": (
            "layer {layer!r}: generator {generator!r} failed to load: {reason}: "
            "{n} shape(s) skipped"
        ),
        "build.layer.idTaken": (
            "layer {layer!r}: the id {id!r} is already used (by the drawings or another "
            "shape): built as {built!r}"
        ),
        "build.floor.inShaft": "floor {floor} lies wholly in a stairwell or shaft: kept whole",
        "build.floor.cut": (
            "floor {floor} is cut in {parts} by stairwells or shafts: {beside} beside it"
        ),
        "build.stairs.cannotServe": "stairs {stairs} cannot serve {wrong}: it joins {floors}",
        "build.stairs.servesTooFew": (
            "stairs {stairs} serves fewer than two floors: it serves all it joins"
        ),
        "build.ramp.cannotServe": "ramp {ramp} cannot serve {wrong}: it joins {floors}",
        "build.ramp.servesTooFew": (
            "ramp {ramp} serves fewer than two floors: it serves all it joins"
        ),
        "build.elevator.cannotServe": (
            "elevator {elevator} cannot serve {wrong}: it joins {floors}"
        ),
        "build.elevator.servesTooFew": (
            "elevator {elevator} serves fewer than two floors: it serves all it joins"
        ),
        "build.elevator.doorTooWide": (
            "elevator {elevator}: a landing door {width:.2f} m wide does not fit its side"
        ),
        "build.elevator.noSide": (
            "elevator {elevator} has no side {side!r} on {floor}: its door is on side 0"
        ),
        "build.zone.parentMissing": (
            "zone {zone!r}: its parent {parent!r} is not a zone of this floor"
        ),
        "build.zone.outsideParent": "zone {zone!r} reaches outside its parent {parent!r}",
        "build.zone.parentCycle": "zone {zone!r}: its parent {parent!r} makes a cycle",
        "build.zone.tooDeep": "zone {zone!r} is more than {max} places deep: it has no parent",
    }
)
