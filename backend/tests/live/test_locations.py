"""Storage locations' state in a view's live connection (ADR-0040): a snapshot of the
view's floors, then what changes, only to views that show locations."""

from datetime import UTC, datetime

from floormesh.core.events import LocationStates
from floormesh.core.locations import Location, LocationChange, LocationIndex, LocationState
from tests.live.conftest import World, live_view

T0 = datetime(2026, 10, 3, 12, tzinfo=UTC)
SQUARE = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0))


class Feed:
    """The locations' state, as the service keeps it."""

    def __init__(self) -> None:
        self.index = LocationIndex()
        self.index.replace(
            Location(
                code=code, map="plant", floor=floor, source="r", footprint=SQUARE, base=0, height=1
            )
            for code, floor in (("A-1", "A1"), ("A-2", "A1"), ("B-1", "B1"))
        )
        self.kept: dict[str, LocationState] = {}

    def states(self, map_slug: str, codes: object = None) -> list[LocationState]:
        return [self.kept[c] for c in sorted(self.kept)] if map_slug == "plant" else []


def state(code: str, occupancy: str = "full") -> LocationState:
    return LocationState.model_validate(
        {"code": code, "occupancy": occupancy, "updated_at": T0, "source": "wms"}
    )


def changed(world: World, *changes: tuple[str, LocationState | None]) -> None:
    world.bus.publish(
        LocationStates(
            ts=T0,
            map="plant",
            changes=tuple(LocationChange(code=c, state=s) for c, s in changes),
        )
    )


async def test_a_view_of_locations_gets_their_state_on_its_floors_then_its_changes(
    world: World,
) -> None:
    feed = Feed()
    feed.kept = {"A-1": state("A-1"), "B-1": state("B-1")}
    world.hub.locations = feed
    shown = world.watch(live_view(locations=True))
    plain = world.watch(live_view(persons="hidden"))  # another feed: no locations

    snapshot = await shown.next()
    assert [(s["map"], s["code"], s["occupancy"]) for s in snapshot["locations"]] == [
        ("plant", "A-1", "full")  # B-1 is on a floor the view does not show
    ]
    assert (await plain.next())["locations"] == []

    changed(world, ("A-2", state("A-2", "partial")), ("B-1", state("B-1", "empty")))
    await world.tick()
    message = await shown.next()
    assert message["type"] == "locations"
    assert [(s["code"], s["occupancy"]) for s in message["states"]] == [("A-2", "partial")]

    changed(world, ("A-1", None), ("A-2", state("A-2", "partial")))  # the same again
    await world.tick()
    message = await shown.next()
    assert (message["states"], message["cleared"]) == ([], [{"map": "plant", "code": "A-1"}])
    assert shown.pending() == []
    assert plain.pending() == []

    late = world.watch(live_view(locations=True))
    assert [s["code"] for s in (await late.next())["locations"]] == ["A-2"]
