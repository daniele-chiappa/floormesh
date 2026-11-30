"""The live state of doors, gates and windows (ADR-0022), from the devices linked to them.

An opening of a map is an entity of source `map`. Its state comes from the
entities linked to it, each by its role:

- `contact`: an opening contact, `attributes.contact` (`open` or `closed`) or
  `attributes.open` (a boolean);
- `actuator`: a piston or a motor, `attributes.position` (0 closed to 1 open)
  and `attributes.moving` (`opening`, `closing`);
- `command`: what commands it, a radio receiver for instance,
  `attributes.command` (`open`, `close`, `stop`).

From them: how open it is (`openness`, from the actuator, else the contact),
whether it moves, the last command, and a status, the first that holds of:

1. `offline`: a device linked to it is missing or offline;
2. `forced`: the contact says open while the actuator says closed and still,
   or, when something commands it, without a command to open: none yet, or a
   `close` it had carried out;
3. `fault`: a command not carried out within the `timeout`, or an actuator
   open while the contact says closed;
4. `opening`, `closing`: it moves;
5. `open`, `closed`, `partial`, by how open it is.

This module decides; `floormesh.openings` keeps the entities and their events.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from pydantic import JsonValue

from floormesh.core.entity import Entity
from floormesh.core.model import ContractModel
from floormesh.core.types import EntityId

type OpeningRole = Literal["contact", "actuator", "command"]
type OpeningStatus = Literal[
    "open", "closed", "partial", "opening", "closing", "fault", "forced", "offline"
]

OPEN: Final = 0.98
CLOSED: Final = 0.02
"""How open is open, and how closed is closed (dead bands of the sensors)."""


class OpeningSource(ContractModel):
    """A device linked to an opening, by its role."""

    entity: EntityId
    role: OpeningRole


@dataclass(frozen=True, slots=True)
class OpeningState:
    status: OpeningStatus | None
    """`None` for an opening no device reports on."""

    openness: float | None
    moving: Literal["opening", "closing"] | None
    commanded: Literal["open", "close", "stop"] | None
    commanded_at: datetime | None
    done: bool
    """Whether the last command was carried out (it opened, or closed)."""

    contact: Literal["open", "closed"] | None
    position: float | None

    def attributes(self) -> dict[str, JsonValue]:
        """What the opening's entity carries: the devices' readings, never their ids."""
        return {
            "openness": self.openness,
            "percent": round(self.openness * 100) if self.openness is not None else None,
            "moving": self.moving,
            "commanded": self.commanded,
            "contact": self.contact,
            "position": self.position,
        }

    def pending(self, now: datetime, timeout: timedelta) -> bool:
        """Whether time alone may still change it (a command running out of time)."""
        return (
            self.commanded in ("open", "close")
            and not self.done
            and self.commanded_at is not None
            and now - self.commanded_at < timeout
        )


def _contact(entity: Entity | None) -> Literal["open", "closed"] | None:
    if entity is None:
        return None
    value = entity.attributes.get("contact")
    if value in ("open", "closed"):
        return value  # type: ignore[return-value]
    flag = entity.attributes.get("open")
    if isinstance(flag, bool):
        return "open" if flag else "closed"
    return None


def _position(entity: Entity | None) -> float | None:
    value = entity.attributes.get("position") if entity is not None else None
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return min(1.0, max(0.0, float(value)))


def derive(
    devices: Mapping[OpeningRole, Entity | None],
    previous: OpeningState | None,
    now: datetime,
    timeout: timedelta,
) -> OpeningState:
    """An opening's state from its devices by role (`None`: linked, but not there)."""
    contact_entity = devices.get("contact")
    actuator = devices.get("actuator")
    receiver = devices.get("command")
    contact = _contact(contact_entity)
    position = _position(actuator)

    command_value = receiver.attributes.get("command") if receiver is not None else None
    commanded = command_value if command_value in ("open", "close", "stop") else None
    if previous is not None and commanded == previous.commanded:
        commanded_at = previous.commanded_at
    else:
        commanded_at = now if commanded is not None else None

    openness = (
        position
        if position is not None
        else (None if contact is None else 1.0 if contact == "open" else 0.0)
    )
    moving_value = actuator.attributes.get("moving") if actuator is not None else None
    moving: Literal["opening", "closing"] | None = (
        moving_value if moving_value in ("opening", "closing") else None  # type: ignore[assignment]
    )
    # An actuator that does not say whether it moves: read it from its position (a contact
    # only says open or closed, it never moves).
    if moving is None and previous is not None and None not in (position, previous.position):
        delta = position - previous.position  # type: ignore[operator]
        if abs(delta) > 0.001:
            moving = "opening" if delta > 0 else "closing"

    done = previous is not None and commanded == previous.commanded and previous.done
    done = done or (commanded == "open" and (openness or 0) >= OPEN)
    done = done or (commanded == "close" and openness is not None and openness <= CLOSED)
    state = OpeningState(
        status=None,
        openness=openness,
        moving=moving,
        commanded=commanded,  # type: ignore[arg-type]
        commanded_at=commanded_at,
        done=done,
        contact=contact,
        position=position,
    )
    if not devices:
        return state
    late = commanded_at is None or now - commanded_at >= timeout

    status: OpeningStatus
    if any(d is None or d.status == "offline" for d in devices.values()):
        status = "offline"
    elif contact == "open" and (
        (position is not None and position <= CLOSED and moving is None)
        or ("command" in devices and (commanded is None or (commanded == "close" and done)))
    ):
        status = "forced"
    elif (commanded in ("open", "close") and not done and late and moving is None) or (
        position is not None and position >= OPEN and contact == "closed"
    ):
        status = "fault"
    elif moving is not None:
        status = moving
    elif openness is None:
        status = "offline"  # devices that say nothing about it
    elif openness >= OPEN:
        status = "open"
    elif openness <= CLOSED:
        status = "closed"
    else:
        status = "partial"
    return OpeningState(
        status=status,
        openness=state.openness,
        moving=state.moving,
        commanded=state.commanded,
        commanded_at=state.commanded_at,
        done=state.done,
        contact=state.contact,
        position=state.position,
    )
