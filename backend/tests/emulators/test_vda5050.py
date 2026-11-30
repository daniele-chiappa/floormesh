"""The VDA 5050 emulator (iteration 21, step 10): AMRs in 2.0 and 3.0 on missions of their
master control, up and down by elevators booked through FloorMesh, told by hand."""

import asyncio
import contextlib
import json
import math
import random
import secrets
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from floormesh.connectors.mqtt import BrokerConfig, client
from floormesh.connectors.vda5050 import (
    Factsheet,
    Factsheet3,
    State,
    State3,
    Vda5050Config,
    Vda5050Connector,
    VdaOrder,
    Visualization,
    Visualization3,
    state_to_patch,
)
from floormesh.core.geometry import Vec2
from floormesh.emulators.vda5050 import (
    DOORS,
    REBOOK,
    RETRY,
    TIMED_WAIT,
    Amr,
    Booking,
    CarSeen,
    Fleet,
    FloorMeshAccess,
    FloorMeshLifts,
    SiteRoutes,
    Vda5050Emulator,
    emulate,
)
from floormesh.mapping.journeys import LIFT_SPEED, FloorPoint, Journey, VerticalLeg, WalkLeg
from floormesh.mapping.manifest import Profile
from tests.connectors.support import make_context
from tests.support import FakeClock

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"
TICK = 0.1
ME = "FloorMesh-AMR-01"
"""What FloorMesh calls the 3.0 AMR."""

SETTINGS: dict[str, Any] = {
    "site": "nowhere",
    "profile": "robot",
    "maps": {"map-a": "A1", "map-b": "B1"},
    "floormesh": {"view": "v", "user": "u", "password": "p", "cars": {"lift": "car"}},
    "stations": {
        "dock": {"floor": "A1", "at": [2, 0]},
        "store": {"floor": "A1", "at": [2, 6]},
        "office": {"floor": "B1", "at": [14, 0]},
    },
    "vehicles": [
        {"serial": "AMR-01", "version": "3.0.0", "stations": ["dock", "office"], "dwell": "10s"},
        {"serial": "AMR-02", "version": "2.0.0", "stations": ["store", "dock"], "dwell": "10s"},
    ],
}


def _walk(floor: str, a: Vec2, b: Vec2) -> WalkLeg:
    return WalkLeg(floor=floor, points=(a, b), length=math.dist(a, b), seconds=0)


class TwoFloors:
    """A1 and B1, 4 m above it, joined by the elevator `lift`, its car at (10, 0), its door
    south of it on A1 and north of it on B1; straight walks."""

    profile = Profile(id="robot", name="Delivery robot", width=0.6, length=0.8)
    elevations: Mapping[str, float] = {"A1": 0.0, "B1": 4.0}

    def journey(self, start: FloorPoint, goal: FloorPoint) -> Journey | None:
        here, there = (start.x, start.y), (goal.x, goal.y)
        legs: tuple[WalkLeg | VerticalLeg, ...] = (_walk(start.floor, here, there),)
        if start.floor != goal.floor:
            up = start.floor == "A1"
            door, out = ((10.0, -1.0), (10.0, 1.0)) if up else ((10.0, 1.0), (10.0, -1.0))
            rise = 4.0 if up else -4.0
            lift = VerticalLeg(
                kind="elevator", vertical="lift", floor=start.floor, to=goal.floor,
                points=(door, (10, 0), (10, 0), out), z=(0, 0, rise, rise), length=4,
                seconds=20,
            )  # fmt: skip
            legs = (_walk(start.floor, here, door), lift, _walk(goal.floor, out, there))
        return Journey(start=start, goal=goal, legs=legs, length=0, seconds=0)

    def shaft_at(self, floor: str, point: Vec2, to: str) -> str | None:
        inside = abs(point[0] - 10) <= 0.6 and abs(point[1]) <= 0.6
        return "lift" if inside and {floor, to} == {"A1", "B1"} else None

    def car_at(self, shaft: str, floor: str) -> Vec2:
        return (10.0, 0.0)


def settings(**changes: Any) -> Vda5050Emulator:
    return Vda5050Emulator.model_validate({**SETTINGS, **changes})


def fleet(**changes: Any) -> Fleet:
    made = Fleet(settings(**changes), TwoFloors(), random.Random(1))  # noqa: S311
    for amr in made.amrs:
        amr.dwell = 0.0  # off at once
    return made


def amr(made: Fleet, serial: str = "AMR-01") -> Amr:
    return next(a for a in made.amrs if a.config.serial == serial)


def run(made: Fleet, seconds: float, until: Any = None) -> None:
    for _ in range(round(seconds / TICK)):
        made.step(TICK)
        if until is not None and until():
            return


def where(vehicle: Amr) -> tuple[str, float, float]:
    return vehicle.map_id, round(vehicle.x, 3), round(vehicle.y, 3)


# --- configuration -------------------------------------------------------------------------


def test_its_file_is_checked_and_read_from_the_environment(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="AMR 'AMR-01': no station attic"):
        settings(vehicles=[{"serial": "AMR-01", "stations": ["dock", "attic"]}])
    with pytest.raises(ValidationError, match="station 'roof': no map of floor 'C1'"):
        settings(stations={**SETTINGS["stations"], "roof": {"floor": "C1", "at": [0, 0]}})
    with pytest.raises(ValidationError, match="serial said twice"):
        settings(vehicles=[SETTINGS["vehicles"][0]] * 2)

    (tmp_path / "e").mkdir()
    file = tmp_path / "e" / "vda5050.yaml"
    file.write_text(
        json.dumps({**SETTINGS, "site": "../site", "floormesh": {
            **SETTINGS["floormesh"], "password": "${SECRET}"}})
    )  # fmt: skip
    loaded = Vda5050Emulator.load(file, environ={"SECRET": "s3cret"})

    assert loaded.site == (tmp_path / "site").resolve()
    assert loaded.floormesh is not None
    assert loaded.floormesh.password.get_secret_value() == "s3cret"


def test_the_demo_s_amrs_have_their_ways_on_the_offices_floors() -> None:
    """The offices' two AMRs: every station of each reached from every other, by the
    elevator between floors."""
    config = Vda5050Emulator.load(DEMO / "emulators" / "vda5050.yaml", environ={})
    routes = SiteRoutes(config.site, config.profile)

    assert (routes.profile.width, routes.profile.length) == (0.6, 0.8)
    assert config.floormesh is not None
    assert config.floormesh.cars == {"lift": "lift-car"}
    for vehicle in config.vehicles:
        for a in vehicle.stations:
            for b in vehicle.stations:
                start, goal = config.stations[a], config.stations[b]
                if a == b:
                    continue
                journey = routes.journey(
                    FloorPoint(floor=start.floor, x=start.at[0], y=start.at[1]),
                    FloorPoint(floor=goal.floor, x=goal.at[0], y=goal.at[1]),
                )
                assert journey is not None, (a, b)
                lifts = [leg for leg in journey.legs if leg.kind == "elevator"]
                assert len(lifts) == (start.floor != goal.floor), (a, b)
                for leg in lifts:
                    car = leg.points[1]
                    assert routes.shaft_at(leg.floor, car, leg.to) == "lift"
                    assert math.dist(routes.car_at("lift", leg.floor), car) < 0.5


# --- what it says ------------------------------------------------------------------------


def test_each_says_what_its_version_says_as_the_connector_reads_it() -> None:
    made = fleet()
    run(made, 1)
    three, two = amr(made), amr(made, "AMR-02")
    connector = Vda5050Config.model_validate(
        {"maps": {"map-a": {"floor": "A1"}, "map-b": {"floor": "B1"}}}
    )

    state3 = State3.model_validate(made.state(three))
    state2 = State.model_validate(made.state(two))
    patch = state_to_patch(state3.common(), connector, "fleet", state3.said())

    assert made.topic(three, "state") == "uagv/v3/FloorMesh/AMR-01/state"
    assert made.topic(two, "state") == "uagv/v2/FloorMesh/AMR-02/state"
    assert (state3.version, state2.version) == ("3.0.0", "2.0.0")
    assert state3.driving
    assert state3.orderId == "AMR-01-mission-1"
    assert patch.id == ME
    assert patch.position is not None
    assert patch.position.floor == "A1"
    assert patch.attributes is not None
    route = patch.attributes["route"]
    assert isinstance(route, list)
    assert [p[2] for p in route] == ["A1", "A1", "B1", "B1", "B1"]  # type: ignore[index]
    assert state2.agvPosition is not None
    assert state2.agvPosition.mapId == "map-a"
    assert Visualization3.model_validate(made.visualization(three)).mobileRobotPosition
    assert Visualization.model_validate(made.visualization(two)).agvPosition
    sheet3 = Factsheet3.model_validate(made.factsheet(three)).physicalParameters
    sheet2 = Factsheet.model_validate(made.factsheet(two)).physicalParameters
    assert (sheet3.length, sheet3.width, sheet2.length, sheet2.width) == (0.8, 0.6, 0.8, 0.6)
    assert made.connection(three, "BROKEN")["connectionState"] == "CONNECTION_BROKEN"
    assert made.connection(two, "BROKEN")["connectionState"] == "CONNECTIONBROKEN"
    headers = [made.state(three)["headerId"] for _ in range(2)]
    assert headers[1] == headers[0] + 1  # a count of its own, a topic each


# --- elevators -------------------------------------------------------------------------


def test_it_books_the_car_waits_for_it_rides_it_and_is_on_the_other_map_once_open() -> None:
    made = fleet()
    vehicle = amr(made)
    run(made, 30, until=lambda: vehicle.lift is not None)

    assert where(vehicle) == ("map-a", 10, -1)  # on the landing
    assert made.bookings == [Booking("car", ME, "A1", "B1")]
    assert made.wants_cars() == {"car"}
    made.cars["car"] = CarSeen("A1", open=True, vehicle=None)  # there, but not for it yet
    run(made, 2)
    assert where(vehicle) == ("map-a", 10, -1)
    assert not vehicle.driving

    made.cars["car"] = CarSeen("A1", open=True, vehicle=ME)
    run(made, 3)
    assert where(vehicle) == ("map-a", 10, 0)  # in the car
    assert made.bookings[-1] == Booking("car", ME, "A1", "B1", aboard=True)  # it says so
    made.cars["car"] = CarSeen(None, open=False, vehicle=ME)  # going up
    run(made, 10)
    assert where(vehicle) == ("map-a", 10, 0)  # still on the map of the floor it got on at
    made.cars["car"] = CarSeen("B1", open=True, vehicle=ME)
    run(made, TICK)
    assert where(vehicle) == ("map-b", 10, 0)
    assert vehicle.floor == "B1"
    assert made.bookings[-1] == Booking("car", ME, "A1", "B1", aboard=False)  # out
    run(made, 10, until=lambda: vehicle.order is None)

    state = made.state(vehicle)
    assert where(vehicle) == ("map-b", 14, 0)
    assert (state["nodeStates"], state["edgeStates"]) == ([], [])
    assert state["lastNodeId"] == "AMR-01-mission-1-n5"
    assert vehicle.station == "office"
    assert state["powerSupply"]["charging"]  # there
    assert made.wants_cars() == set()


def test_what_it_saw_of_the_car_on_a_ride_before_does_not_count() -> None:
    made = fleet()
    vehicle = amr(made)
    run(made, 30, until=lambda: vehicle.lift is not None)
    made.cars["car"] = CarSeen("A1", open=True, vehicle=ME)
    run(made, 3)
    made.cars["car"] = CarSeen("B1", open=True, vehicle=ME)  # and left there, as last seen
    run(made, 60, until=lambda: vehicle.station == "office")
    run(made, 15, until=lambda: vehicle.lift is not None)  # back down, from B1

    assert vehicle.lift is not None
    assert made.cars == {}
    made.cars["car"] = CarSeen("A1", open=True, vehicle=None)
    run(made, 5)
    assert where(vehicle) == ("map-b", 10, 1)  # on the landing, still


def test_it_books_the_car_again_while_it_waits() -> None:
    made = fleet()
    vehicle = amr(made)
    run(made, 30, until=lambda: vehicle.lift is not None)
    made.bookings.clear()

    run(made, REBOOK + 0.5)

    assert made.bookings == [Booking("car", ME, "A1", "B1")]


def test_it_says_again_it_is_in_the_car_while_the_car_goes() -> None:
    made = fleet()
    vehicle = amr(made)
    run(made, 30, until=lambda: vehicle.lift is not None)
    made.cars["car"] = CarSeen("A1", open=True, vehicle=ME)
    run(made, 3)
    made.cars["car"] = CarSeen(None, open=False, vehicle=ME)  # going up, a long way
    made.bookings.clear()

    run(made, REBOOK + 0.5)

    assert made.bookings == [Booking("car", ME, "A1", "B1", aboard=True)]


def test_with_no_car_to_book_it_waits_and_rides_as_long_as_a_car_would() -> None:
    made = fleet(floormesh=None)
    vehicle = amr(made)
    run(made, 30, until=lambda: vehicle.lift is not None)
    started = made.now

    run(made, 60, until=lambda: vehicle.map_id == "map-b")

    assert made.bookings == []
    assert made.now - started == pytest.approx(TIMED_WAIT + 1 + 4 / LIFT_SPEED + DOORS, abs=0.3)


# --- told by hand -------------------------------------------------------------------------


def order(order_id: str, *points: tuple[float, float, str], update: int = 0) -> dict[str, Any]:
    nodes = [
        {"nodeId": f"{order_id}-{i}", "sequenceId": 2 * i, "released": True,
         "nodePosition": {"x": x, "y": y, "mapId": map_id}}
        for i, (x, y, map_id) in enumerate(points)
    ]  # fmt: skip
    edges = [
        {"edgeId": f"{order_id}-e{i}", "sequenceId": 2 * i + 1, "released": True}
        for i in range(len(points) - 1)
    ]
    checked = VdaOrder.model_validate(
        {"orderId": order_id, "orderUpdateId": update, "nodes": nodes, "edges": edges}
    )
    return checked.written("v3")


def test_an_order_by_hand_suspends_its_mission_which_goes_on_once_it_is_done() -> None:
    made = fleet()
    vehicle = amr(made)
    run(made, 2)
    assert vehicle.order_id == "AMR-01-mission-1"

    made.receive(vehicle, "order", order("by-hand", (4, 0, "map-a"), (4, 5, "map-a")))
    run(made, 20, until=lambda: vehicle.order is None)

    assert where(vehicle) == ("map-a", 4, 5)
    state = made.state(vehicle)
    assert state["orderId"] == "by-hand"
    assert not state["powerSupply"]["charging"]  # not at a station of its own
    run(made, RETRY + 1)
    assert vehicle.order_id == "AMR-01-mission-2"
    assert vehicle.order is not None
    assert vehicle.order.mission == "office"  # where it was going
    made.receive(vehicle, "order", order("AMR-01-mission-2", (4, 0, "map-a")))  # one it has
    assert vehicle.order.mission == "office"


def test_an_order_by_hand_up_the_shaft_books_the_car_too() -> None:
    made = fleet()
    vehicle = amr(made, "AMR-02")  # on A1, going from station to station on it
    run(made, 1)
    made.receive(
        vehicle, "order", order("up", (10, -1, "map-a"), (10, 0, "map-b"), (12, 0, "map-b"))
    )
    run(made, 20, until=lambda: vehicle.lift is not None)

    assert where(vehicle) == ("map-a", 10, -1)
    assert Booking("car", "FloorMesh-AMR-02", "A1", "B1") in made.bookings
    made.cars["car"] = CarSeen("A1", open=True, vehicle="FloorMesh-AMR-02")
    run(made, 3)
    assert where(vehicle) == ("map-a", 10, 0)
    made.cars["car"] = CarSeen("B1", open=True, vehicle="FloorMesh-AMR-02")
    run(made, 5, until=lambda: vehicle.order is None)
    assert where(vehicle) == ("map-b", 12, 0)


def test_instant_actions_pause_resume_and_cancel_it() -> None:
    made = fleet()
    vehicle = amr(made)
    run(made, 1)

    def act(kind: str) -> None:
        made.receive(
            vehicle, "instantActions",
            {"actions": [{"actionId": kind, "actionType": kind, "blockingType": "NONE"}]},
        )  # fmt: skip

    act("startPause")
    paused = where(vehicle)
    run(made, 3)
    state = made.state(vehicle)
    assert where(vehicle) == paused
    assert (state["paused"], state["driving"]) == (True, False)
    act("stopPause")
    run(made, 1)
    assert where(vehicle) != paused
    act("cancelOrder")
    stopped = where(vehicle)
    run(made, 5)
    act("factsheetRequest")
    act("dance")

    state = made.state(vehicle)
    assert where(vehicle) == stopped
    assert state["nodeStates"] == []
    assert state["orderId"] == "AMR-01-mission-1"  # its last one
    assert vehicle.factsheet_asked
    assert [(a["actionType"], a["actionStatus"]) for a in state["actionStates"]] == [
        ("startPause", "FINISHED"), ("stopPause", "FINISHED"), ("cancelOrder", "FINISHED"),
        ("factsheetRequest", "FINISHED"), ("dance", "FAILED"),
    ]  # fmt: skip


def test_cancelled_in_the_car_it_drives_out_and_stops() -> None:
    made = fleet()
    vehicle = amr(made)
    run(made, 30, until=lambda: vehicle.lift is not None)
    made.cars["car"] = CarSeen("A1", open=True, vehicle=ME)
    run(made, 3)
    made.receive(vehicle, "instantActions", {"actions": [{"actionType": "cancelOrder"}]})
    made.cars["car"] = CarSeen("B1", open=True, vehicle=ME)
    run(made, 10, until=lambda: vehicle.order is None)

    assert where(vehicle) == ("map-b", 10, 1)  # out of the car, not on to its station
    assert vehicle.suspended is None


def test_an_order_it_cannot_drive_is_an_error_in_its_state() -> None:
    made = fleet()
    vehicle = amr(made)
    run(made, 1)

    made.receive(vehicle, "order", order("lost", (3, 3, "map-z")))
    errors = made.state(vehicle)["errors"]
    made.receive(vehicle, "order", {"orderId": "broken", "nodes": [3]})

    assert errors[0]["errorType"] == "orderError"
    assert errors[0]["errorLevel"] == "WARNING"
    assert made.state(vehicle)["errors"][0]["errorType"] == "validationError"
    assert vehicle.order_id == "AMR-01-mission-1"  # still on its mission


# --- FloorMesh --------------------------------------------------------------------------


async def test_it_reads_the_cars_and_books_them_as_a_signed_in_user() -> None:
    asked: list[tuple[str, str, Any]] = []
    sessions = iter([True, False, True, True])  # the second request finds its session over

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        asked.append((request.method, request.url.path, body))
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={}, headers={"set-cookie": "s=1; Path=/"})
        if not next(sessions):
            return httpx.Response(401)
        if request.url.path == "/graphql":
            entities = [
                {"id": "lift-car", "attributes": {"car": {"level": "O0"}, "doors": 1.0,
                                                   "vehicle": ME}},
                {"id": "lift-2", "attributes": {"car": {"level": None}, "doors": 0.0}},
                {"id": "desk-1", "attributes": {}},
            ]  # fmt: skip
            return httpx.Response(200, json={"data": {"view": {"live": {"entities": entities}}}})
        return httpx.Response(200, json={"outcome": "done", "message": "called"})

    access = FloorMeshAccess.model_validate(
        {"url": "http://fm", "view": "offices", "user": "operator", "password": "x",
         "cars": {"lift": "lift-car"}}
    )  # fmt: skip
    lifts = FloorMeshLifts(access, httpx.MockTransport(answer))
    try:
        cars = await lifts.cars({"lift-car", "lift-2"})
        refused = await lifts.book(Booking("lift-car", ME, "O0", "O1"))
    finally:
        await lifts.close()

    assert cars == {
        "lift-car": CarSeen("O0", open=True, vehicle=ME),
        "lift-2": CarSeen(None, open=False, vehicle=None),
    }
    assert refused is None
    assert [(m, p) for m, p, _ in asked] == [
        ("POST", "/api/auth/login"), ("POST", "/graphql"),
        ("POST", "/api/views/offices/entities/lift-car/actions/call-for-vehicle"),
        ("POST", "/api/auth/login"),
        ("POST", "/api/views/offices/entities/lift-car/actions/call-for-vehicle"),
    ]  # fmt: skip
    assert asked[0][2] == {"identifier": "operator", "password": "x"}
    assert asked[-1][2] == {"fields": {"vehicle": ME, "floor": "O0", "to": "O1", "aboard": "no"}}


async def test_a_car_that_does_not_take_aboard_is_booked_as_before() -> None:
    """A car whose elevator widget is of before 0.13.0: its action has no `aboard`."""
    asked: list[dict[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={}, headers={"set-cookie": "s=1; Path=/"})
        fields = json.loads(request.content)["fields"]
        asked.append(fields)
        if "aboard" in fields:
            return httpx.Response(422, json={"detail": "unknown field(s) aboard"})
        return httpx.Response(200, json={"outcome": "done", "message": "called"})

    access = FloorMeshAccess.model_validate(
        {"url": "http://fm", "view": "offices", "user": "operator", "password": "x",
         "cars": {"lift": "lift-car"}}
    )  # fmt: skip
    lifts = FloorMeshLifts(access, httpx.MockTransport(answer))
    try:
        first = await lifts.book(Booking("lift-car", ME, "O0", "O1"))
        then = await lifts.book(Booking("lift-car", ME, "O0", "O1", aboard=True))
    finally:
        await lifts.close()

    assert (first, then) == (None, None)
    assert ["aboard" in fields for fields in asked] == [True, False, False]  # once, then not
    assert not lifts.says


# --- over a broker -------------------------------------------------------------------------


async def test_the_connector_reads_both_through_a_broker_and_orders_them(
    mqtt_broker: BrokerConfig, clock: FakeClock
) -> None:
    interface = f"test-{secrets.token_hex(4)}"
    config = settings(
        broker=mqtt_broker.model_dump(), interface=interface, floormesh=None, tick="50ms"
    )
    reader = Vda5050Connector(
        f"fleet-{interface}",
        Vda5050Config.model_validate(
            {
                "broker": mqtt_broker.model_dump(),
                "interface": interface,
                "major_version": "any",
                "commands": True,
                "maps": {"map-a": {"floor": "A1"}, "map-b": {"floor": "B1"}},
            }
        ),
        make_context(clock),
        type_name="vda5050",
    )
    store = reader.context.ingestor.store
    await reader.start()
    running = asyncio.create_task(emulate(config, TwoFloors()))
    try:
        for _ in range(250):
            three, two = store.get(ME), store.get("FloorMesh-AMR-02")
            if three and two and three.attributes.get("size") and two.attributes.get("size"):
                break
            await asyncio.sleep(0.02)
        assert three is not None
        assert two is not None
        assert three.attributes["protocol_version"] == "3.0.0"
        assert "protocol_version" not in two.attributes  # 2.x says no such thing
        assert three.position is not None
        assert three.position.floor == "A1"
        assert two.attributes["size"] == [0.8, 0.6, 0.5]  # its height too
        outcome = await reader.command(three, "stop", {})
        assert outcome[0] == "accepted"
        for _ in range(250):
            if (store.get(ME) or three).status == "paused":
                break
            await asyncio.sleep(0.02)
        assert (store.get(ME) or three).status == "paused"
    finally:
        running.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await running
        await reader.stop()
        async with client(mqtt_broker, f"cleaner-{interface}") as mqtt:  # no retained left
            for serial, major in (("AMR-01", "v3"), ("AMR-02", "v2")):
                for name in ("connection", "factsheet"):
                    topic = f"{interface}/{major}/FloorMesh/{serial}/{name}"
                    await mqtt.publish(topic, b"", qos=1, retain=True)


def test_amrs_start_where_their_first_station_is() -> None:
    made = fleet()
    assert [where(a) for a in made.amrs] == [("map-a", 2, 0), ("map-a", 2, 6)]
    assert [a.entity_id for a in made.amrs] == [ME, "FloorMesh-AMR-02"]
    renamed = fleet(floormesh={**SETTINGS["floormesh"], "entity_id": "{serial_number}"})
    assert renamed.amrs[0].entity_id == "AMR-01"
