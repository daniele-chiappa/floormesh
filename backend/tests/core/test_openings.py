"""The live state of openings from their devices (ADR-0022)."""

from datetime import timedelta
from typing import Any

import pytest

from floormesh.core.entity import Entity
from floormesh.core.openings import OpeningRole, OpeningState, derive
from tests.support import T0

TIMEOUT = timedelta(seconds=30)


def device(kind: str, status: str | None = None, **attributes: Any) -> Entity:
    return Entity.model_validate(
        {
            "id": f"{kind}-1",
            "kind": kind,
            "source": "sim",
            "status": status,
            "attributes": attributes,
        }
    )


def state(
    devices: dict[OpeningRole, Entity | None], previous: OpeningState | None = None, at: float = 0
) -> OpeningState:
    return derive(devices, previous, T0 + timedelta(seconds=at), TIMEOUT)


def test_an_opening_with_no_devices_has_no_status() -> None:
    nothing = state({})
    assert (nothing.status, nothing.openness) == (None, None)


@pytest.mark.parametrize(
    ("devices", "status", "openness"),
    [
        ({"contact": device("contact", contact="open")}, "open", 1),
        ({"contact": device("contact", contact="closed")}, "closed", 0),
        ({"contact": device("contact", open=True)}, "open", 1),
        ({"actuator": device("piston", position=0.5)}, "partial", 0.5),
        ({"actuator": device("piston", position=0.4, moving="opening")}, "opening", 0.4),
        ({"actuator": device("piston", position=1.7)}, "open", 1),  # clamped
        ({"contact": None}, "offline", None),  # linked, but not there
        ({"contact": device("contact", status="offline", contact="open")}, "offline", 1),
        ({"contact": device("contact")}, "offline", None),  # it says nothing
        # The actuator closed and still, the contact open: forced.
        (
            {
                "actuator": device("piston", position=0),
                "contact": device("contact", contact="open"),
            },
            "forced",
            0,
        ),
        # The actuator open, the contact closed: they disagree.
        (
            {
                "actuator": device("piston", position=1),
                "contact": device("contact", contact="closed"),
            },
            "fault",
            1,
        ),
        # Something commands it, but it was opened without a command.
        (
            {"contact": device("contact", contact="open"), "command": device("receiver")},
            "forced",
            1,
        ),
    ],
)
def test_the_status_follows_the_devices(
    devices: dict[OpeningRole, Entity | None], status: str, openness: float | None
) -> None:
    derived = state(devices)
    assert (derived.status, derived.openness) == (status, openness)


def test_a_command_is_carried_out_in_time_or_the_opening_is_at_fault() -> None:
    closed = device("contact", contact="closed")
    ordered = state({"contact": closed, "command": device("receiver", command="open")})
    assert (ordered.status, ordered.commanded, ordered.done) == ("closed", "open", False)
    assert ordered.pending(T0 + timedelta(seconds=10), TIMEOUT)
    waiting = state({"contact": closed, "command": device("receiver", command="open")}, ordered, 20)
    assert waiting.status == "closed"  # still in time
    late = state({"contact": closed, "command": device("receiver", command="open")}, waiting, 31)
    assert (late.status, late.commanded_at) == ("fault", T0)

    opened = state(
        {
            "contact": device("contact", contact="open"),
            "command": device("receiver", command="open"),
        },
        ordered,
        12,
    )
    assert (opened.status, opened.done) == ("open", True)
    # Closed by hand long after: not a fault, the command was carried out.
    by_hand = state({"contact": closed, "command": device("receiver", command="open")}, opened, 600)
    assert by_hand.status == "closed"


def test_opened_after_it_closed_on_command_is_forced() -> None:
    close = device("receiver", command="close")
    shut = state({"contact": device("contact", contact="closed"), "command": close})
    assert (shut.status, shut.done) == ("closed", True)
    broken = state({"contact": device("contact", contact="open"), "command": close}, shut, 90)
    assert broken.status == "forced"


def test_movement_is_read_from_the_position_when_the_actuator_does_not_say() -> None:
    first = state({"actuator": device("piston", position=0.2)})
    rising = state({"actuator": device("piston", position=0.5)}, first, 1)
    assert (rising.status, rising.moving) == ("opening", "opening")
    still = state({"actuator": device("piston", position=0.5)}, rising, 2)
    assert (still.status, still.moving) == ("partial", None)


def test_its_entity_carries_the_readings_never_the_devices() -> None:
    derived = state(
        {"contact": device("contact", contact="open"), "actuator": device("piston", position=1)}
    )
    assert derived.attributes() == {
        "openness": 1,
        "percent": 100,
        "moving": None,
        "commanded": None,
        "contact": "open",
        "position": 1,
    }
