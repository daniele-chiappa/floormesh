"""An editor follows the draft it is open on: told of each change, a person's or an
agent's (iteration 16, step 12)."""

from floormesh.live.drafts import touched
from tests.api.conftest import Api, AppFactory
from tests.api.test_floor_edit_api import edit, rack
from tests.api.test_maps_api import make_map
from tests.api.test_mcp_api import agent
from tests.api.test_mcp_maps import call
from tests.api.test_tokens import new_token
from tests.api.test_ws_api import ws


async def hall_id(api: Api) -> str:
    return str((await api.get("/api/maps/hall")).json()["id"])


async def test_an_editor_is_told_of_each_change_of_the_draft(running_app: AppFactory) -> None:
    async with running_app() as api:
        await api.as_user("editor")
        await make_map(api, "hall")
        hall = await hall_id(api)
        async with ws(api) as client:
            await client.send({"type": "subscribe", "map": "hall"})
            now = await client.receive()  # the draft as it is, first
            assert (now["type"], now["change"]) == ("draft", "current")
            assert now["etag"] == (await api.get("/api/maps/hall/draft")).json()["etag"]

            done = await edit(api, {"upsert": [rack("rack-1", 10)]})
            told = await client.receive()
            assert told["type"] == "draft"
            assert (told["map"], told["change"], told["via"]) == ("hall", "edited", None)
            assert told["etag"] == done.json()["draft"]["etag"]
            assert told["by"] == "Editor"

            token = await new_token(api, access="write", resources=[{"type": "map", "id": hall}])
            await api.as_user("editor")
            async with agent(api, token["secret"]) as mcp:
                changed = await call(
                    mcp, "edit_features", map="hall", remove=["rack-1"], check=False
                )
            told = await client.receive()
            assert (told["via"], told["etag"]) == ("mcp", changed["etag"])
            assert told["by"] == "Wallboard hall A"  # the token's name

            assert (await api.post("/api/maps/hall/publish")).status_code == 200
            told = await client.receive()
            assert (told["change"], told["etag"]) == ("published", None)


async def test_only_its_editors_follow_a_draft(running_app: AppFactory) -> None:
    async with running_app() as api:
        await api.as_user("editor")
        await make_map(api, "hall")  # private to its maker
        await api.as_user("viewer")
        async with ws(api) as client:
            await client.send({"type": "subscribe", "map": "hall"})
            refused = await client.receive()
        assert (refused["type"], refused["code"]) == ("error", "not_found")


async def test_an_edit_tells_its_editors_what_it_touched(running_app: AppFactory) -> None:
    async with running_app() as api:
        await api.as_user("editor")
        await make_map(api, "hall")
        async with ws(api) as client:
            await client.send({"type": "subscribe", "map": "hall"})
            assert (await client.receive())["agent"] is None
            await edit(api, {"upsert": [rack("rack-1", 10), rack("rack-2", 14)]})
            told = await client.receive()
            assert told["elements"] == {
                "floor": "B1", "added": ["rack-1", "rack-2"], "changed": [], "removed": [],
                "shown": [], "hidden": [], "more": 0,
            }  # fmt: skip
            await edit(api, {"upsert": [rack("rack-1", 12)], "remove": ["rack-2"]})
            told = await client.receive()
            assert (told["elements"]["changed"], told["elements"]["removed"]) == (
                ["rack-1"], ["rack-2"],
            )  # fmt: skip

            await api.put_bytes("/api/maps/hall/draft/files/notes.txt", b"no floor", "text/plain")
            assert (await client.receive())["elements"] is None  # not a floor's edit


def test_a_message_names_so_many_elements_and_counts_the_others() -> None:
    told = touched("B1", added=["a", "b"], changed=["c"], removed=["d"], shown=["e"], limit=3)
    assert (told.added, told.changed, told.removed, told.shown, told.more) == (
        ("a", "b"), ("c",), (), (), 2,
    )  # fmt: skip
    assert touched("B1", added=["a"]).more == 0
