"""Backups of a FloorMesh instance: its database and its asset storage, in one archive.

`create_backup` writes a gzipped tar:

- `floormesh-backup.json`: the format, FloorMesh's version, the schema's revision, each
  table's columns and rows, the history's partitions (their days);
- `tables/<table>.csv`: each table, as `COPY` writes it (CSV with a header). They are
  read in one `REPEATABLE READ` transaction: a consistent picture of the database,
  taken while the server runs;
- `assets/<key>`: every file of the asset storage (maps' sources, widgets' files,
  built scenes).

Sessions are left out: they are no use elsewhere, and they would be secrets. The
backup still holds password hashes and every other secret of the database: keep it as
safe as the database itself.

`restore_backup` puts it back into a database without FloorMesh's tables (or, with
`replace`, into one whose tables it drops first):

1. it brings the schema to the backup's revision;
2. it makes the history's partitions and loads the tables, in one transaction;
3. it sets the sequences, then migrates to the latest revision: a backup of an
   earlier version comes back upgraded.

Then it puts back the assets. The server should be stopped meanwhile.
"""

import io
import mimetypes
import re
import tarfile
import tempfile
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path
from typing import IO, Any, Final

from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from floormesh import __version__
from floormesh.core.model import ContractModel
from floormesh.core.types import utc_now
from floormesh.storage.assets import AssetStorage
from floormesh.storage.database import Base
from floormesh.storage.migrate import alembic_config, current_revision, head_revision, upgrade
from floormesh.storage.partitions import create_partitions, partitions_of
from floormesh.storage.tables import PARTITIONED_BY_DAY

FORMAT: Final = 1
MANIFEST: Final = "floormesh-backup.json"
TABLES: Final = "tables/"
ASSETS: Final = "assets/"
LEFT_OUT: Final = frozenset({"sessions"})
"""Tables not backed up: sessions are no use elsewhere, and would be secrets."""

_NAME: Final = re.compile(r"^[a-z_][a-z0-9_]*$")


class BackupError(RuntimeError):
    """The backup cannot be made or restored; the message says why."""


class TableInfo(ContractModel):
    name: str
    columns: tuple[str, ...]
    rows: int
    days: tuple[date, ...] = ()
    """A table partitioned by day: its partitions."""


class Manifest(ContractModel):
    format: int
    version: str
    """FloorMesh's version that made it."""

    revision: str
    """The database schema's revision (Alembic)."""

    created_at: datetime
    tables: tuple[TableInfo, ...]
    """In the order they load in (those they refer to first)."""

    assets: int


class BackupSummary(ContractModel):
    revision: str
    tables: int
    rows: int
    assets: int


def _partitioned() -> frozenset[str]:
    return frozenset(
        table.name
        for table in Base.metadata.sorted_tables
        if table.dialect_options["postgresql"].get("partition_by")
        == PARTITIONED_BY_DAY["postgresql_partition_by"]
    )


def _quoted(name: str) -> str:
    if not _NAME.match(name):
        raise BackupError(f"unexpected name {name!r}")
    return f'"{name}"'


async def _driver(connection: AsyncConnection) -> Any:
    """The asyncpg connection under SQLAlchemy's, for `COPY`."""
    raw = await connection.get_raw_connection()
    return raw.driver_connection


# --- making a backup -------------------------------------------------------------------


async def create_backup(
    engine: AsyncEngine, assets: AssetStorage, out: IO[bytes], *, at: str | None = None
) -> BackupSummary:
    """Write a backup of the database behind `engine` and of `assets` into `out`. The
    database is at the latest revision (or at `at`: tests make backups of earlier ones)."""
    expected = at or head_revision()
    revision = await current_revision(engine)
    if revision is None or revision != expected:
        raise BackupError(
            f"the database is at {revision or 'no revision'}, not {expected}:"
            " run `floormesh db upgrade` first"
        )
    partitioned = _partitioned()
    tables = [t.name for t in Base.metadata.sorted_tables if t.name not in LEFT_OUT]
    with tempfile.TemporaryDirectory(prefix="floormesh-backup-") as scratch:
        infos: list[TableInfo] = []
        async with engine.connect() as base:
            connection = await base.execution_options(
                isolation_level="REPEATABLE READ", postgresql_readonly=True
            )
            async with connection.begin():
                driver = await _driver(connection)
                present = await _tables(connection)
                for name in (t for t in tables if t in present):  # an earlier revision's
                    columns = await _columns(connection, name)
                    days = (
                        tuple(sorted(await partitions_of(connection, name)))
                        if name in partitioned
                        else ()
                    )
                    listed = ", ".join(_quoted(c) for c in columns)
                    status = await driver.copy_from_query(
                        f"SELECT {listed} FROM {_quoted(name)}",  # noqa: S608 - checked names
                        output=str(Path(scratch) / f"{name}.csv"),
                        format="csv",
                        header=True,
                    )
                    infos.append(
                        TableInfo(name=name, columns=columns, rows=_copied(status), days=days)
                    )
        keys = sorted(await assets.keys(""))
        manifest = Manifest(
            format=FORMAT,
            version=__version__,
            revision=revision,
            created_at=utc_now(),
            tables=tuple(infos),
            assets=len(keys),
        )
        with tarfile.open(fileobj=out, mode="w|gz") as archive:
            _add(archive, MANIFEST, manifest.model_dump_json(indent=2).encode())
            for info in infos:
                archive.add(Path(scratch) / f"{info.name}.csv", arcname=f"{TABLES}{info.name}.csv")
            for key in keys:
                _add(archive, f"{ASSETS}{key}", await assets.get(key))
    return BackupSummary(
        revision=revision,
        tables=len(infos),
        rows=sum(i.rows for i in infos),
        assets=len(keys),
    )


async def _tables(connection: AsyncConnection) -> set[str]:
    rows = await connection.execute(
        text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
        )
    )
    return {row[0] for row in rows}


async def _columns(connection: AsyncConnection, table: str) -> tuple[str, ...]:
    rows = await connection.execute(
        text(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_schema = current_schema() AND table_name = :table"
            " ORDER BY ordinal_position"
        ),
        {"table": table},
    )
    return tuple(row[0] for row in rows)


def _copied(status: str) -> int:
    """`COPY 42` → 42."""
    return int(status.rsplit(" ", 1)[-1]) if status.startswith("COPY") else 0


def _add(archive: tarfile.TarFile, name: str, data: bytes) -> None:
    member = tarfile.TarInfo(name)
    member.size = len(data)
    member.mtime = int(utc_now().timestamp())
    archive.addfile(member, io.BytesIO(data))


# --- restoring one ---------------------------------------------------------------------


async def restore_backup(
    engine: AsyncEngine, assets: AssetStorage, source: IO[bytes], *, replace: bool = False
) -> BackupSummary:
    """Put the backup in `source` back into the database and the asset storage."""
    with tarfile.open(fileobj=source, mode="r|gz") as archive:
        members = iter(archive)
        manifest = _manifest(archive, next(members, None))
        await _make_room(engine, replace=replace)
        await upgrade(engine, manifest.revision)
        loaded, pending = await _load_tables(engine, archive, members, manifest)
        await upgrade(engine, "head")
        if replace:
            for key in await assets.keys(""):
                await assets.delete(key)
        count = 0
        for member in _then(pending, members):
            if member.name.startswith(ASSETS) and member.isfile():
                key = member.name.removeprefix(ASSETS)
                handle = archive.extractfile(member)
                if handle is None:
                    continue
                kind = mimetypes.guess_type(key)[0] or "application/octet-stream"
                await assets.put(key, handle.read(), kind)
                count += 1
    return BackupSummary(
        revision=manifest.revision,
        tables=len(manifest.tables),
        rows=loaded,
        assets=count,
    )


def _manifest(archive: tarfile.TarFile, first: tarfile.TarInfo | None) -> Manifest:
    handle = archive.extractfile(first) if first is not None and first.name == MANIFEST else None
    if handle is None:
        raise BackupError("not a FloorMesh backup: it does not start with its manifest")
    manifest = Manifest.model_validate_json(handle.read())
    if manifest.format != FORMAT:
        raise BackupError(f"backup format {manifest.format}, this version reads {FORMAT}")
    if not _known(manifest.revision):
        raise BackupError(
            f"the backup's schema ({manifest.revision}, FloorMesh {manifest.version}) is newer"
            f" than this version knows ({__version__}): restore it with a newer one"
        )
    return manifest


def _known(revision: str) -> bool:
    try:
        return ScriptDirectory.from_config(alembic_config()).get_revision(revision) is not None
    except CommandError:
        return False


async def _make_room(engine: AsyncEngine, *, replace: bool) -> None:
    """No FloorMesh tables left: none there, or (`replace`) all of them dropped."""
    async with engine.begin() as connection:
        ours = await _tables(connection) & {*Base.metadata.tables, "alembic_version"}
        if not ours:
            return
        if not replace:
            raise BackupError(
                "the database already has FloorMesh's tables: restore into an empty"
                " database, or replace what it holds (--replace)"
            )
        for name in sorted(ours):
            await connection.execute(text(f"DROP TABLE IF EXISTS {_quoted(name)} CASCADE"))


async def _load_tables(
    engine: AsyncEngine,
    archive: tarfile.TarFile,
    members: Iterator[tarfile.TarInfo],
    manifest: Manifest,
) -> tuple[int, tarfile.TarInfo | None]:
    """Load the tables' members (they come first), in one transaction; the first member
    after them, if any."""
    tables = {info.name: info for info in manifest.tables}
    loaded = 0
    after: tarfile.TarInfo | None = None
    async with engine.begin() as connection:
        names = ", ".join(_quoted(n) for n in tables)
        await connection.execute(text(f"TRUNCATE {names} CASCADE"))  # the migrations' own rows
        for info in manifest.tables:
            if info.days:
                await create_partitions(connection, info.name, info.days)
        # Tables refer to each other both ways (a map and its published version): no order
        # loads them. Their foreign keys are dropped, then made again, checking every row.
        keys = await _foreign_keys(connection)
        for table, name, _ in keys:
            await connection.execute(
                text(f"ALTER TABLE {_quoted(table)} DROP CONSTRAINT {_quoted(name)}")
            )
        driver = await _driver(connection)
        for member in members:
            if not member.name.startswith(TABLES):
                after = member
                break
            name = member.name.removeprefix(TABLES).removesuffix(".csv")
            entry = tables.get(name)
            handle = archive.extractfile(member)
            if entry is None or handle is None:
                raise BackupError(f"unexpected member {member.name!r}")
            if entry.rows:
                await driver.copy_to_table(
                    name, source=handle, columns=list(entry.columns), format="csv", header=True
                )
            loaded += entry.rows
        for table, name, definition in keys:
            await connection.execute(
                text(f"ALTER TABLE {_quoted(table)} ADD CONSTRAINT {_quoted(name)} {definition}")
            )
        await _sequences(connection, manifest)
    return loaded, after


async def _foreign_keys(connection: AsyncConnection) -> list[tuple[str, str, str]]:
    """(table, constraint, definition) of the schema's foreign keys (partitions' own left
    out: they follow their table's)."""
    rows = await connection.execute(
        text(
            "SELECT t.relname, c.conname, pg_get_constraintdef(c.oid) FROM pg_constraint c"
            " JOIN pg_class t ON t.oid = c.conrelid"
            " JOIN pg_namespace n ON n.oid = c.connamespace"
            " WHERE c.contype = 'f' AND c.conparentid = 0 AND n.nspname = current_schema()"
            " ORDER BY t.relname, c.conname"
        )
    )
    return [(row[0], row[1], row[2]) for row in rows]


async def _sequences(connection: AsyncConnection, manifest: Manifest) -> None:
    """Sequences past the rows loaded (the audit log's and the alarm journal's ids)."""
    for info in manifest.tables:
        for column in info.columns:
            sequence = await connection.scalar(
                text("SELECT pg_get_serial_sequence(:table, :column)"),
                {"table": info.name, "column": column},
            )
            if sequence is None:
                continue
            await connection.execute(
                text(
                    f"SELECT setval(:sequence, COALESCE((SELECT MAX({_quoted(column)})"  # noqa: S608
                    f" FROM {_quoted(info.name)}), 0) + 1, false)"
                ),
                {"sequence": sequence},
            )


def _then(
    first: tarfile.TarInfo | None, rest: Iterator[tarfile.TarInfo]
) -> Iterator[tarfile.TarInfo]:
    if first is not None:
        yield first
    yield from rest
