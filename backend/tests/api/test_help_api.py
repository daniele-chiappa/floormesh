"""The guides the instance serves to its help pages."""

from pathlib import Path

from tests.api.conftest import AppFactory

DOCS = Path(__file__).resolve().parents[3] / "docs"


async def test_who_signed_in_reads_the_guides_and_the_decisions_of_this_version(
    running_app: AppFactory,
) -> None:
    async with running_app(docs_dir=DOCS) as api:
        assert (await api.get("/api/help")).status_code == 401
        assert (await api.get("/api/help/views")).status_code == 401
        await api.login("viewer")

        guides = (await api.get("/api/help")).json()["guides"]
        names = [g["name"] for g in guides]
        assert {"views", "maps", "editor", "embedding"} <= set(names)
        views = next(g for g in guides if g["name"] == "views")
        assert views == {"name": "views", "title": "Maps, views and share links", "kind": "guide"}
        decision = "adr/0074-the-interface-in-more-languages"
        assert decision in names
        assert next(g for g in guides if g["name"] == decision)["kind"] == "decision"
        assert "adr/0000-template" not in names  # the template is no decision
        # The guides first, then the decisions.
        kinds = [g["kind"] for g in guides]
        assert kinds == sorted(kinds, key=lambda k: k != "guide")

        page = (await api.get("/api/help/views")).json()
        assert page["markdown"] == (DOCS / "views.md").read_text()
        assert page["kind"] == "guide"
        response = await api.get(f"/api/help/{decision}")
        assert response.status_code == 200
        assert response.json()["markdown"].startswith("# ")


async def test_nothing_outside_the_guides_is_read(running_app: AppFactory, tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    (docs / "adr").mkdir(parents=True)
    (docs / "one.md").write_text("Without a heading.\n")
    (docs / "notes.txt").write_text("# Not a guide\n")
    (tmp_path / "secret.md").write_text("# Secret\n")
    async with running_app(docs_dir=docs) as api:
        await api.login("viewer")
        assert (await api.get("/api/help")).json() == {
            "guides": [{"name": "one", "title": "one", "kind": "guide"}]
        }
        for name in ("..%2Fsecret", "adr%2F..%2F..%2Fsecret", "notes", "notes.txt", "one.md"):
            response = await api.get(f"/api/help/{name}")
            assert response.status_code == 404, name


async def test_an_instance_without_guides_lists_none(running_app: AppFactory) -> None:
    async with running_app(docs_dir=None) as api:
        await api.login("viewer")
        assert (await api.get("/api/help")).json() == {"guides": []}
        assert (await api.get("/api/help/views")).status_code == 404
