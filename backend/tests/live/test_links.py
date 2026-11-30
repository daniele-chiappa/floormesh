"""Relations in live sessions (ADR-0021): drawn only between what the session sees."""

from typing import Any

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.state import EntityStore
from floormesh.live.links import RelationLinks, relation_link_id
from floormesh.live.protocol import LiveEntity
from floormesh.views.models import PersonsPrivacy
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.package import build_package
from floormesh.widgets.registry import WidgetRegistry
from tests.live.conftest import World, live_view
from tests.support import pos

ICON = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><rect width="1" height="1"/></svg>'
)


def link_ids(message: dict[str, Any]) -> list[str]:
    return sorted(link["id"] for link in message["links"])


async def test_an_agv_is_linked_to_its_access_points_while_the_view_shows_them(
    world: World,
) -> None:
    world.put("AP-05", "access_point", 10, 14)  # away from the test zones
    world.put("AP-02", "access_point", 3, 18)
    wifi = {"ap": "AP-05", "ap_candidates": [{"id": "AP-02", "rssi": -80}]}
    world.put("agv-01", "agv", 3, 14, attributes=wifi)
    client = world.watch(live_view())

    snapshot = await client.next()
    links = {link["id"]: link for link in snapshot["links"]}
    assert sorted(links) == ["ap:agv-01:AP-05", "ap_candidates:agv-01:AP-02"]
    ap = links["ap:agv-01:AP-05"]
    assert (ap["origin"], ap["kind"], ap["status"]) == ("relation", "ap", None)
    assert ap["a"] == {"id": "agv-01", "port": None, "anchor": [3, 14, 0], "floor": "A1"}
    assert ap["b"] == {"id": "AP-05", "port": None, "anchor": [10, 14, 0], "floor": "A1"}
    assert ap["segments"] == [{"floor": "A1", "points": [[3, 14, 0], [10, 14, 0]], "tray": None}]
    assert ap["length"] == 7
    assert (ap["widget"]["widget"], ap["widget"]["line"]["dash"]) == ("wifi-association", [4, 3])
    candidate = links["ap_candidates:agv-01:AP-02"]
    assert (candidate["widget"]["widget"], candidate["widget"]["states"]) == (
        "wifi-candidate",
        ["weak"],  # rssi -80: relation.rssi < -75
    )

    # The access point moves: its link follows, in the same delta.
    world.put("AP-05", "access_point", 12, 14)
    await world.tick()
    delta = await client.next()
    assert link_ids(delta) == ["ap:agv-01:AP-05"]
    assert delta["links"][0]["b"]["anchor"] == [12, 14, 0]

    # The AGV roams: the old links go, the new one comes.
    world.put("agv-01", "agv", 3, 14, attributes={"ap": "AP-02", "ap_candidates": []})
    await world.tick()
    delta, removed = await client.next(), await client.next()
    assert link_ids(delta) == ["ap:agv-01:AP-02"]
    assert (removed["type"], removed["ids"]) == ("removed", [])
    assert removed["links"] == ["ap:agv-01:AP-05", "ap_candidates:agv-01:AP-02"]

    # The access point is gone: so is the link to it.
    world.remove("AP-02")
    await world.tick()
    removed = await client.next()
    assert (removed["ids"], removed["links"]) == (["AP-02"], ["ap:agv-01:AP-02"])
    assert client.pending() == []


async def test_links_never_point_at_what_the_session_does_not_see(world: World) -> None:
    world.put("AP-05", "access_point", 10, 14)
    world.put("AP-09", "access_point", 10, 16, floor="A2")  # a floor the views do not show
    candidates = [{"id": "AP-09", "rssi": -60}, {"id": "ghost", "rssi": -50}]
    world.put("agv-01", "agv", 3, 14, attributes={"ap": "AP-05", "ap_candidates": candidates})
    agvs_only = world.watch(live_view(filters={"kinds": ["agv"]}))
    no_candidates = world.watch(live_view(links={"hide": ["ap_candidates"]}))
    everything = world.watch(live_view())

    assert (await agvs_only.next())["links"] == []  # the access points are filtered out
    assert link_ids(await no_candidates.next()) == ["ap:agv-01:AP-05"]
    assert link_ids(await everything.next()) == ["ap:agv-01:AP-05"]  # AP-09, ghost: unseen

    # AP-09 comes to the floor shown: sessions that see it get the link at once.
    world.put("AP-09", "access_point", 10, 16, floor="A1")
    await world.tick()
    assert link_ids(await everything.next()) == ["ap_candidates:agv-01:AP-09"]
    assert (await no_candidates.next())["links"] == []  # the view hides candidates
    assert agvs_only.pending() == []


def relate(persons: PersonsPrivacy, *entities: Entity) -> RelationLinks:
    """The relations a session with this privacy shows, for a forklift naming its driver."""
    generic = WidgetRegistry.load().get("generic")
    assert generic is not None
    forklift = build_package(
        {
            "id": "forklift",
            "match": {"kind": "forklift"},
            "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}},
            "relations": [{"id": "driver", "to": "attributes.driver"}],
        },
        {"icon.svg": ICON},
        label="forklift",
    )
    store = EntityStore()
    for entity in entities:
        store.put(entity)
    widgets = WidgetEngine(WidgetRegistry([generic, forklift]), store, EventBus())
    view = live_view(persons=persons)
    sent: dict[str, LiveEntity] = {}
    for entity in entities:
        shown = view.evaluate(entity, frozenset(), widgets)
        if isinstance(shown, LiveEntity):
            sent[entity.id] = shown
    links = RelationLinks(view)
    links.update(sent, sent, store, widgets)
    return links


def test_people_take_part_in_relations_only_in_full() -> None:
    forklift = Entity(
        id="fork-01", kind="forklift", source="s", position=pos(1, 1), attributes={"driver": "p-7"}
    )
    driver = Entity(id="p-7", kind="person", source="s", position=pos(2, 1))

    assert [link.id for link in relate("full", forklift, driver).shown] == ["driver:fork-01:p-7"]
    for privacy in ("anonymized", "aggregated", "hidden"):
        assert relate(privacy, forklift, driver).shown == [], privacy


def test_relation_ids_stay_ids() -> None:
    assert relation_link_id("ap", "agv-01", "AP-05") == "ap:agv-01:AP-05"
    long = relation_link_id("ap", "a" * 100, "b" * 100)
    assert len(long) <= 128
    assert long.startswith("ap:")
    assert long == relation_link_id("ap", "a" * 100, "b" * 100)
