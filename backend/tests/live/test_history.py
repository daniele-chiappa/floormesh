from datetime import timedelta
from typing import Any

import pytest

from floormesh.core.history import HistorySample, InMemoryHistorySink
from floormesh.live.history import Replay, ReplayError, replay
from floormesh.live.privacy import pseudonym
from floormesh.live.view import LiveView
from tests.live.conftest import KEY, World, live_view
from tests.support import at, pos


async def sink_with(*samples: tuple[str, str, float, float, str, float]) -> InMemoryHistorySink:
    """Samples as (entity, kind, x, y, floor, seconds after T0)."""
    sink = InMemoryHistorySink()
    await sink.write(
        [
            HistorySample(entity_id=e, kind=k, position=pos(x, y, floor=f, t=t))
            for e, k, x, y, f, t in samples
        ]
    )
    return sink


async def run(world: World, view: LiveView, sink: InMemoryHistorySink, **options: Any) -> Replay:
    return await replay(
        view,
        entities=world.store.snapshot(),
        membership=world.zones.membership,
        locate=world.zones.locate,
        widgets=world.widgets,
        history=sink,
        since=options.pop("since", at(0)),
        until=options.pop("until", at(600)),
        **options,
    )


def trails(result: Replay) -> dict[str, list[tuple[float, float]]]:
    return {t.entity_id: [(p.x, p.y) for p in t.points] for t in result.trails}


async def test_only_what_the_view_shows_now_is_replayed(world: World) -> None:
    world.put("agv-01", "agv", 1, 1)
    world.put("fork-01", "forklift", 2, 2)
    sink = await sink_with(
        ("agv-01", "agv", 0, 0, "A1", 10),
        ("agv-01", "agv", 5, 0, "B1", 20),  # another floor
        ("agv-01", "agv", 1, 1, "A1", 30),
        ("fork-01", "forklift", 3, 3, "A1", 10),  # not shown by the view
        ("agv-99", "agv", 3, 3, "A1", 10),  # gone from the site
        ("agv-01", "agv", 9, 9, "A1", 900),  # outside the range
    )

    result = await run(world, live_view(filters={"kinds": ["agv"]}), sink)

    assert trails(result) == {"agv-01": [(0, 0), (1, 1)]}
    assert result.trails[0].kind == "agv"
    assert result.truncated is False


async def test_zone_filtered_views_replay_inside_their_zones_only(world: World) -> None:
    world.put("agv-01", "agv", 15, 5)  # in the press area now
    sink = await sink_with(
        ("agv-01", "agv", 5, 5, "A1", 10),
        ("agv-01", "agv", 12, 5, "A1", 20),
        ("agv-01", "agv", 15, 5, "A1", 30),
    )

    result = await run(world, live_view(filters={"zones": ["press-area"]}), sink)

    assert trails(result) == {"agv-01": [(12, 5), (15, 5)]}


async def test_people_have_a_trail_only_as_they_are(world: World) -> None:
    world.put("badge-1", "person", 1, 1, attributes={"name": "Ada"})
    sink = await sink_with(("badge-1", "person", 1, 1, "A1", 10))
    anonymized = live_view("anonymized")
    alias = pseudonym(KEY, anonymized.view_id, "badge-1")

    shown = await run(world, anonymized, sink)
    by_alias = await run(world, anonymized, sink, entity_ids=[alias])
    hidden = await run(world, live_view("hidden"), sink)
    counted = await run(world, live_view("aggregated"), sink)
    full = await run(world, live_view("full"), sink)

    # Where someone went is not shown under a pseudonym (ADR-0023).
    assert trails(shown) == trails(by_alias) == {}
    assert trails(hidden) == trails(counted) == {}
    assert list(trails(full)) == ["badge-1"]


async def test_long_replays_are_truncated(world: World) -> None:
    world.put("agv-01", "agv", 1, 1)
    sink = await sink_with(*(("agv-01", "agv", i, 0, "A1", i) for i in range(10)))

    result = await run(world, live_view(), sink, max_samples=4)

    assert result.truncated
    assert len(result.trails[0].points) == 4


@pytest.mark.parametrize(
    ("since", "until", "message"),
    [(at(10), at(0), "before since"), (at(0), at(0) + timedelta(hours=25), "at most 24 h")],
)
async def test_bad_ranges(world: World, since: Any, until: Any, message: str) -> None:
    with pytest.raises(ReplayError, match=message):
        await run(world, live_view(), InMemoryHistorySink(), since=since, until=until)
