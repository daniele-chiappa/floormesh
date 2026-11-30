from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from floormesh.core.entity import EntityPatch
from floormesh.core.events import DoorForced
from floormesh.core.recorders import WidgetEventStarted
from floormesh.runtime import Runtime, SchemaOutOfDateError
from floormesh.settings import Settings
from floormesh.storage.assets import FilesystemAssetStorage
from floormesh.storage.database import create_engine
from floormesh.storage.history import PostgresHistorySink
from tests.conftest import create_database, drop_database, throwaway_name
from tests.support import at, pos


async def test_uses_postgres_for_history_when_configured(database_url: str, tmp_path: Path) -> None:
    settings = Settings(
        database_url=SecretStr(database_url), assets_backend="filesystem", assets_path=tmp_path
    )
    runtime = Runtime.from_settings(settings)

    await runtime.start()
    await runtime.stop()

    assert isinstance(runtime.history._sink, PostgresHistorySink)
    assert isinstance(runtime.assets, FilesystemAssetStorage)


async def test_refuses_to_start_on_an_outdated_schema(
    admin_database_url: str, tmp_path: Path
) -> None:
    name = throwaway_name()
    url = await create_database(admin_database_url, name)
    runtime = Runtime(engine=create_engine(url), assets=FilesystemAssetStorage(tmp_path))
    try:
        with pytest.raises(SchemaOutOfDateError, match="run `floormesh db upgrade`"):
            await runtime.start()
    finally:
        await runtime.engine.dispose()  # type: ignore[union-attr]
        await drop_database(admin_database_url, name)


EXAMPLE_WIDGETS = Path(__file__).resolve().parents[3] / "examples" / "widgets"


async def test_records_states_events_and_widget_events_in_postgres(
    database_url: str, tmp_path: Path
) -> None:
    settings = Settings(
        database_url=SecretStr(database_url),
        assets_backend="filesystem",
        assets_path=tmp_path,
        widgets_dir=EXAMPLE_WIDGETS,
    )
    runtime = Runtime.from_settings(settings)
    await runtime.start()
    try:
        # An AGV (its widget keeps battery and ap, not what it does not declare), in error.
        runtime.ingestor.ingest(
            EntityPatch.model_validate(
                {
                    "id": "agv-rec",
                    "source": "sim",
                    "kind": "agv",
                    "position": pos(1, 1),
                    "status": "error",
                    "attributes": {"battery": 12, "ap": "AP-01", "colour": "red"},
                }
            )
        )
        door = DoorForced(
            ts=at(5), entity_id="agv-rec", kind="agv", status="forced", previous="closed"
        )
        runtime.bus.publish(door)
        runtime.events.widget_event(
            WidgetEventStarted(
                ts=at(5),
                widget="agv-generic",
                rule="battery-low",
                on="entity.updated",
                entity_id="agv-rec",
                source=None,
                expires=None,
            )
        )
    finally:
        await runtime.stop()  # its recorders write what they have on the way out

    engine = create_engine(database_url)
    try:
        async with engine.connect() as connection:
            states = (
                await connection.execute(
                    text("SELECT op, data FROM entity_history WHERE entity_id = 'agv-rec'")
                )
            ).all()
            events = (
                await connection.execute(
                    text(
                        "SELECT type, kind, subject FROM event_history"
                        " WHERE entity_id = 'agv-rec' ORDER BY type"
                    )
                )
            ).all()
        [(op, data)] = states
        assert op == "full"
        assert data["status"] == "error"
        assert data["attributes"] == {"battery": 12, "ap": "AP-01"}
        assert [tuple(e) for e in events] == [
            ("door.forced", "agv", None),
            ("widget.event", "agv", "battery-low"),
        ]
    finally:
        await engine.dispose()
