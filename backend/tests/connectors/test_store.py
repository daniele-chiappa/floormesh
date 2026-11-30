"""Connector instances in the database, and who may write them (ADR 0032)."""

import uuid
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.auth.access import CONNECTORS_MANAGE, Access, Principal, TeamGrant
from floormesh.auth.directory import Directory
from floormesh.connectors.manager import ConnectorInstance, ConnectorsFile
from floormesh.connectors.registry import ConnectorRegistry
from floormesh.connectors.service import ConnectorService
from floormesh.connectors.store import ConnectorStore, FileManagedError
from floormesh.storage.tables import AuditEntry
from floormesh.views.errors import (
    ConflictError,
    ForbiddenError,
    InvalidError,
    NotFoundError,
    StaleRevisionError,
)

Sessions = async_sessionmaker[AsyncSession]


def mqtt(instance_id: str, password: str = "env:MQTT_PASSWORD", **fields: Any) -> ConnectorInstance:
    return ConnectorInstance.model_validate(
        {
            "id": instance_id,
            "type": "mqtt-generic-out",
            "config": {
                "broker": {"host": "${MQTT_HOST:-mosquitto}", "password": password},
                "events": ["zone.entered"],
                "publications": [{"topic": "alerts/{event.entity_id}", "payload": {}}],
            },
        }
        | fields
    )


@pytest.fixture
async def people(sessions: Sessions) -> dict[str, Principal]:
    """Users of the database (the audit log names them), with what they may do."""
    directory = Directory(sessions)
    found = {}
    for name, admin, permissions in (
        ("admin", True, ()), ("manager", False, (CONNECTORS_MANAGE,)), ("reader", False, ()),
    ):  # fmt: skip
        user = await directory.create_user(username=name, password=None, is_admin=admin)
        team = TeamGrant(
            team_id=uuid.uuid4(), name="t", access=Access.READ, permissions=frozenset(permissions)
        )
        found[name] = Principal(
            user_id=user.id, username=name, display_name=name, is_admin=admin, teams=(team,)
        )
    return found


@pytest.fixture
def store(sessions: Sessions) -> ConnectorStore:
    return ConnectorStore(sessions)


@pytest.fixture
def service(store: ConnectorStore) -> ConnectorService:
    return ConnectorService(store, ConnectorRegistry.discover(), environ={"MQTT_PASSWORD": "x"})


async def actions(sessions: Sessions) -> list[tuple[str, dict[str, Any]]]:
    async with sessions() as session:
        rows = await session.scalars(
            select(AuditEntry)
            .where(AuditEntry.resource_type == "connector")
            .order_by(AuditEntry.id)
        )
        return [(row.action, row.details) for row in rows]


async def test_the_file_is_written_into_the_database_at_every_start(
    store: ConnectorStore, sessions: Sessions
) -> None:
    first = await store.sync_file(ConnectorsFile(connectors=(mqtt("a"), mqtt("b"))))
    assert (first.added, first.updated, first.removed) == (["a", "b"], [], [])
    again = await store.sync_file(ConnectorsFile(connectors=(mqtt("a"), mqtt("b"))))
    assert (again.added, again.updated, again.removed) == ([], [], [])  # nothing changed

    changed = await store.sync_file(ConnectorsFile(connectors=(mqtt("a", enabled=False),)))
    assert (changed.updated, changed.removed) == (["a"], ["b"])
    [a] = await store.list_instances()
    assert (a.definition.id, a.definition.enabled, a.managed_by, a.revision) == (
        "a", False, "file", 2,
    )  # fmt: skip
    # As written: references, the environment unread.
    assert a.definition.config["broker"] == {
        "host": "${MQTT_HOST:-mosquitto}", "password": "env:MQTT_PASSWORD",
    }  # fmt: skip
    audit = await actions(sessions)
    assert [(action, d.get("change")) for action, d in audit] == [
        ("connector.sync", "add"), ("connector.sync", "add"),
        ("connector.sync", "update"), ("connector.sync", "remove"),
    ]  # fmt: skip


async def test_the_files_instances_are_read_only_until_taken_over(
    store: ConnectorStore, service: ConnectorService, people: dict[str, Principal]
) -> None:
    await store.sync_file(ConnectorsFile(connectors=(mqtt("a"),)))
    manager = people["admin"]
    with pytest.raises(FileManagedError, match="take it over"):
        await service.update(manager, mqtt("a", enabled=False))
    with pytest.raises(FileManagedError):
        await service.delete(manager, "a")

    taken = await service.take_over(manager, "a")
    assert (taken.managed_by, taken.revision) == ("database", 2)
    updated = await service.update(manager, mqtt("a", enabled=False), revision=2)
    assert (updated.definition.enabled, updated.revision) == (False, 3)
    # From now on the file's entry of that id is left alone.
    report = await store.sync_file(ConnectorsFile(connectors=(mqtt("a"),)))
    assert report.ignored == ["a"]
    assert (await store.get("a")).definition.enabled is False
    # And the file no longer having it does not remove it.
    assert (await store.sync_file(ConnectorsFile())).removed == []
    assert (await store.get("a")).managed_by == "database"


async def test_changes_carry_revisions(
    service: ConnectorService, people: dict[str, Principal]
) -> None:
    manager = people["manager"]
    made = await service.create(manager, mqtt("out"))
    assert (made.managed_by, made.revision) == ("database", 1)
    with pytest.raises(ConflictError, match="already exists"):
        await service.create(manager, mqtt("out"))
    await service.update(manager, mqtt("out", lost_after="30s"), revision=1)
    with pytest.raises(StaleRevisionError, match="revision 2, not 1"):
        await service.update(manager, mqtt("out"), revision=1)
    with pytest.raises(StaleRevisionError):
        await service.delete(manager, "out", revision=1)
    await service.delete(manager, "out", revision=2)
    with pytest.raises(NotFoundError):
        await service.instance(manager, "out")


async def test_writing_needs_connectors_manage(
    service: ConnectorService, people: dict[str, Principal]
) -> None:
    await service.create(people["admin"], mqtt("by-admin"))
    await service.create(people["manager"], mqtt("by-team"))
    reader = people["reader"]
    assert [i.definition.id for i in await service.instances(reader)] == ["by-admin", "by-team"]
    with pytest.raises(ForbiddenError, match="connectors:manage"):
        await service.create(reader, mqtt("nope"))
    with pytest.raises(ForbiddenError):
        await service.delete(reader, "by-team")


@pytest.mark.parametrize(
    ("definition", "problem"),
    [
        (mqtt("x", password="s3cret"), "broker.password is a secret"),
        (mqtt("x", password="env:NOT_SET"), "environment variable NOT_SET not set"),
        (mqtt("manual"), "a source of FloorMesh itself"),
        (mqtt("x", type="no-such-type"), "unknown connector type"),
    ],
)
async def test_what_cannot_be_built_is_not_saved(
    service: ConnectorService,
    sessions: Sessions,
    people: dict[str, Principal],
    definition: ConnectorInstance,
    problem: str,
) -> None:
    with pytest.raises(InvalidError, match=problem) as refused:
        await service.create(people["admin"], definition)
    assert "s3cret" not in str(refused.value)
    assert await service.instances(people["reader"]) == []
    assert await actions(sessions) == []
