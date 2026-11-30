"""What a view shows now and its places (ADR-0025), for REST, GraphQL and MCP alike."""

from floormesh.core.containment import anchor
from floormesh.live.access import Grant
from floormesh.live.places import ViewPlaces, view_places
from floormesh.live.view import Snapshot
from floormesh.runtime import Runtime
from floormesh.stations.attendance import CLOCK_KINDS


def places(runtime: Runtime, grant: Grant) -> ViewPlaces:
    """The tree of the places the view shows, with what it shows in each."""
    store = runtime.store
    return view_places(
        grant.view,
        runtime.places,
        store.snapshot(),
        runtime.zones.membership,
        runtime.widget_engine,
        placed=lambda entity: anchor(store, entity),
        shifts=runtime.shifts,
        now=runtime.clock(),
        present=runtime.attendance.by_place(
            runtime.places,
            runtime.zones.membership,
            [e.id for e in store.snapshot() if e.kind in CLOCK_KINDS],
        ),
        assigned=runtime.assigned.places if runtime.assigned is not None else None,
        energy=runtime.energy,
    )


def snapshot(runtime: Runtime, grant: Grant) -> Snapshot:
    """Everything the view shows now, as the WebSocket's first message has it."""
    store = runtime.store
    return grant.view.snapshot(
        store.snapshot(),
        runtime.zones.membership,
        runtime.widget_engine,
        placed=lambda entity: anchor(store, entity),
    )
