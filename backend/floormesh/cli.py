"""`floormesh` command line.

    floormesh serve [--migrate]           run the server (and the web client: FLOORMESH_WEB_DIR)
    floormesh db upgrade [REVISION]       apply migrations (default: head)
    floormesh db downgrade REVISION       revert migrations
    floormesh db current                  show the applied revision
    floormesh users list                  list users
    floormesh users create USERNAME       create a user (password prompted, or --password-stdin)
    floormesh users password USERNAME     set a user's password (--must-change: theirs to choose)
    floormesh backup create FILE|-        back up the database and the assets (- : to stdout)
    floormesh backup restore FILE|-       restore a backup (into an empty database, or --replace)
    floormesh map build SITE_DIR          build a site's floor scenes (no database needed)
    floormesh history measure             how much room history takes, in a scratch database
    floormesh emulate modbus FILE         serve emulated meters over Modbus TCP (demos, tests)
    floormesh emulate aas FILE            serve emulated shells over the AAS API (--pack DIR: AASX)
    floormesh emulate opcua FILE          serve emulated machines over OPC UA (Machinery)
    floormesh emulate vda5050 FILE        run emulated AMRs over MQTT (VDA 5050 2.0 and 3.0)
    floormesh energy backfill             make up a demo's past of hourly totals (a year)

Passwords are never taken as arguments, so that they do not end up in shell history.
"""

import argparse
import asyncio
import contextlib
import getpass
import sys
from collections import Counter
from collections.abc import Awaitable, Callable
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine

from floormesh import __version__, logs
from floormesh.auth.directory import Directory, DirectoryError
from floormesh.auth.passwords import WeakPasswordError
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.gltf import scene_to_glb
from floormesh.mapping.sitedir import load_site_directory
from floormesh.settings import Settings
from floormesh.storage.assets import AssetStorage, create_asset_storage
from floormesh.storage.backup import BackupError, BackupSummary, create_backup, restore_backup
from floormesh.storage.database import create_engine, session_factory
from floormesh.storage.migrate import current_revision, downgrade, head_revision, upgrade
from floormesh.storage.volume import Scenario, measure, report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="floormesh")
    parser.add_argument("--version", action="version", version=f"floormesh {__version__}")
    groups = parser.add_subparsers(dest="group", required=True)

    serve = groups.add_parser("serve", help="run the server, as in production")
    serve.add_argument("--host", default="0.0.0.0", help="address to listen on")  # noqa: S104
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--migrate", action="store_true", help="apply the database migrations first")

    db = groups.add_parser("db", help="database migrations").add_subparsers(
        dest="command", required=True
    )
    db.add_parser("upgrade").add_argument("revision", nargs="?", default="head")
    db.add_parser("downgrade").add_argument("revision")
    db.add_parser("current")

    users = groups.add_parser("users", help="user accounts").add_subparsers(
        dest="command", required=True
    )
    users.add_parser("list")
    create = users.add_parser("create")
    create.add_argument("username")
    create.add_argument("--email")
    create.add_argument("--display-name")
    create.add_argument("--admin", action="store_true", help="instance administrator")
    create.add_argument("--password-stdin", action="store_true")
    password = users.add_parser("password")
    password.add_argument("username")
    password.add_argument("--password-stdin", action="store_true")
    for command in (create, password):
        command.add_argument(
            "--must-change",
            action="store_true",
            help="the user chooses a new password at the next sign-in",
        )

    backup = groups.add_parser("backup", help="backups (database and assets)").add_subparsers(
        dest="command", required=True
    )
    backup.add_parser("create").add_argument("file", help="the archive to write, - for stdout")
    restore = backup.add_parser("restore")
    restore.add_argument("file", help="the archive to read, - for stdin")
    restore.add_argument(
        "--replace", action="store_true", help="drop what the database and the storage hold first"
    )

    site = groups.add_parser("map", help="site maps").add_subparsers(dest="command", required=True)
    build = site.add_parser("build", help="build scene.json / scene.glb for every floor")
    build.add_argument("site_dir", type=Path)
    build.add_argument("--out", type=Path, help="write <floor>.scene.json and .glb here")
    build.add_argument("--no-glb", action="store_true", help="skip the baked 3D scene")

    history = groups.add_parser("history", help="history (ADR-0023)").add_subparsers(
        dest="command", required=True
    )
    measure = history.add_parser(
        "measure",
        help="write a simulated site's history into a database made (and dropped) for it,"
        " on the server of FLOORMESH_DATABASE_URL, and report its size a day",
    )
    measure.add_argument("--entities", type=int, default=500)
    measure.add_argument("--minutes", type=float, default=10, help="simulated time")

    emulate = groups.add_parser("emulate", help="emulated devices").add_subparsers(
        dest="command", required=True
    )
    modbus = emulate.add_parser("modbus", help="meters over Modbus TCP (ADR-0048)")
    modbus.add_argument("file", type=Path, help="the emulator's YAML file")
    aas = emulate.add_parser("aas", help="an AAS repository of machines' shells (ADR-0049)")
    aas.add_argument("file", type=Path, help="the emulator's YAML file")
    aas.add_argument("--pack", type=Path, metavar="DIR", help="write AASX packages instead")
    opcua = emulate.add_parser(
        "opcua", help="machines over OPC UA, as Machinery has them (ADR-0054)"
    )
    opcua.add_argument("file", type=Path, help="the emulator's YAML file")
    vda5050 = emulate.add_parser(
        "vda5050", help="AMRs over MQTT, in VDA 5050 2.0 and 3.0, on a site's floors"
    )
    vda5050.add_argument("file", type=Path, help="the emulator's YAML file")

    energy = groups.add_parser("energy", help="energy (ADR-0048)").add_subparsers(
        dest="command", required=True
    )
    backfill = energy.add_parser(
        "backfill",
        help="make up the hourly totals of the simulators' meters and benches (from"
        " FLOORMESH_CONNECTORS_FILE and FLOORMESH_SHIFTS_FILE) before their first real hour",
    )
    backfill.add_argument("--days", type=float, default=396)
    backfill.add_argument(
        "--intervention-days", type=float, default=30, help="when the saving began, days ago"
    )
    backfill.add_argument("--emulator", type=Path, help="an emulator's file: its meters too")
    backfill.add_argument(
        "--machines", type=Path, help="an OPC UA emulator's file: its machines' OEE too"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.group == "map":
        return _map_build(args.site_dir, args.out, glb=not args.no_glb)
    if args.group == "serve":
        return _serve(args.host, args.port, migrate=args.migrate)
    if args.group == "emulate":
        if args.command == "aas":
            return _emulate_aas(args.file, args.pack)
        if args.command == "opcua":
            return _emulate_opcua(args.file)
        if args.command == "vda5050":
            return _emulate_vda5050(args.file)
        return _emulate(args.file)
    url = Settings().database_url
    if url is None:
        print("FLOORMESH_DATABASE_URL is not set", file=sys.stderr)
        return 2
    command: Callable[[str], Awaitable[int]]
    if args.group == "history":
        command = lambda u: _measure(u, args.entities, args.minutes)  # noqa: E731
    elif args.group == "energy":
        command = lambda u: _energy_backfill(u, args)  # noqa: E731
    elif args.group == "backup":
        return _backup(url.get_secret_value(), args.command, args.file, args.__dict__)
    elif args.group == "db":
        command = lambda u: _db(u, args.command, getattr(args, "revision", None))  # noqa: E731
    else:
        command = lambda u: _users(u, args)  # noqa: E731
    try:
        return asyncio.run(command(url.get_secret_value()))
    except (DirectoryError, WeakPasswordError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


async def _energy_backfill(url: str, args: argparse.Namespace) -> int:
    from datetime import timedelta

    from floormesh.connectors.manager import ConnectorsFile
    from floormesh.connectors.simulator import SimulatorConfig
    from floormesh.core.shifts import ShiftCalendar, ShiftsFile
    from floormesh.core.types import utc_now
    from floormesh.emulators.modbus import ModbusEmulator
    from floormesh.emulators.opcua import OpcUaEmulator
    from floormesh.energy.backfill import EmulatedLoad, backfill_totals
    from floormesh.oee.backfill import emulated as emulated_machines
    from floormesh.oee.stops import PostgresStops
    from floormesh.storage.partitions import HistoryPartitions
    from floormesh.storage.totals import PostgresTotals
    from floormesh.widgets.totals import hour_of

    settings = Settings()
    simulators = []
    if settings.connectors_file is not None:
        for instance in ConnectorsFile.load(settings.connectors_file).connectors:
            if instance.type == "simulator":
                config = SimulatorConfig.model_validate(instance.config)
                simulators.append((config.crew, config.meters))
    shifts = (
        ShiftCalendar(ShiftsFile.load(settings.shifts_file))
        if settings.shifts_file is not None
        else ShiftCalendar()
    )
    emulator = ModbusEmulator.load(args.emulator) if args.emulator is not None else None
    emulated = (
        [
            EmulatedLoad(m.id, m.base, m.running, m.paused, m.off, emulator.intervention)
            for m in emulator.meters
        ]
        if emulator is not None
        else []
    )
    engine = create_engine(url)
    try:
        sessions = session_factory(engine)
        until = hour_of(utc_now())
        since = until - timedelta(days=args.days)
        written = await backfill_totals(
            PostgresTotals(sessions, HistoryPartitions(sessions), lambda: shifts.file.timezone),
            simulators,
            emulated,
            shifts.schedule(()),
            since=since,
            until=until,
            intervention_days=args.intervention_days,
            machines=emulated_machines(OpcUaEmulator.load(args.machines))
            if args.machines is not None
            else (),
            stops_sink=PostgresStops(sessions),
        )
    finally:
        await engine.dispose()
    print(f"{written} hourly totals made up, since {since:%Y-%m-%d}")
    return 0


def _emulate(file: Path) -> int:
    """Serve emulated meters until interrupted."""
    from floormesh.emulators.modbus import ModbusEmulator, emulate

    settings = Settings()
    logs.configure(settings.log_output, settings.log_level, stdlib=True)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(emulate(ModbusEmulator.load(file)))
    return 0


def _emulate_opcua(file: Path) -> int:
    """Serve emulated machines until interrupted."""
    from floormesh.emulators.opcua import OpcUaEmulator, emulate

    settings = Settings()
    logs.configure(settings.log_output, settings.log_level, stdlib=True)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(emulate(OpcUaEmulator.load(file)))
    return 0


def _emulate_vda5050(file: Path) -> int:
    """Run emulated AMRs until interrupted."""
    from floormesh.emulators.vda5050 import Vda5050Emulator, emulate

    settings = Settings()
    logs.configure(settings.log_output, settings.log_level, stdlib=True)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(emulate(Vda5050Emulator.load(file)))
    return 0


def _emulate_aas(file: Path, pack: Path | None) -> int:
    """Serve emulated shells until interrupted, or write them as AASX packages."""
    from floormesh.emulators.aas import AasEmulator, repository
    from floormesh.emulators.aas import pack as write

    config = AasEmulator.load(file)
    if pack is not None:
        for path in write(config, pack):
            print(path)
        return 0
    import structlog
    import uvicorn

    from floormesh.api.aas_repository import standalone_app

    settings = Settings()
    logs.configure(settings.log_output, settings.log_level, stdlib=True)
    app = standalone_app(repository(config), config.prefix)
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=config.host,
            port=config.port,
            log_config=None,
            access_log=False,
            lifespan="off",
        )
    )
    structlog.get_logger("floormesh.emulators.aas").info(
        "aas emulator serving", port=config.port, shells=[s.entity for s in config.shells]
    )
    with contextlib.suppress(KeyboardInterrupt):
        server.run()
    return 0


def _serve(host: str, port: int, *, migrate: bool) -> int:
    """One process (ADR-0005): the state, the bus and the WebSocket hub live in it."""
    import uvicorn

    settings = Settings()
    logs.configure(settings.log_output, settings.log_level, stdlib=True)
    if migrate and settings.database_url is not None:
        asyncio.run(_db(settings.database_url.get_secret_value(), "upgrade", None))
    uvicorn.run(
        "floormesh.api.app:create_app",
        factory=True,
        host=host,
        port=port,
        proxy_headers=True,
        forwarded_allow_ips=settings.trusted_proxies,
        server_header=False,
        ws_per_message_deflate=settings.ws_compression,
        log_config=None,  # the root logger's (`logs.configure`): the same format
        access_log=False,  # the backend logs each request, with its id
    )
    return 0


async def _db(url: str, command: str, revision: str | None) -> int:
    engine = create_engine(url)
    try:
        if command == "upgrade":
            await upgrade(engine, revision or "head")
        elif command == "downgrade":
            await downgrade(engine, revision or "-1")
        current = await current_revision(engine)
        print(f"database at {current or 'base'} (latest: {head_revision()})")
    finally:
        await engine.dispose()
    return 0


def _backup(url: str, command: str, file: str, options: dict[str, object]) -> int:
    """The archive is a file, or stdout / stdin (`-`): `docker compose exec -T` pipes it."""
    with contextlib.ExitStack() as stack:
        if command == "create":
            out = sys.stdout.buffer if file == "-" else stack.enter_context(Path(file).open("wb"))
            work = lambda engine, assets: create_backup(engine, assets, out)  # noqa: E731
        else:
            source = sys.stdin.buffer if file == "-" else stack.enter_context(Path(file).open("rb"))
            replace = bool(options.get("replace"))
            work = lambda engine, assets: restore_backup(  # noqa: E731
                engine, assets, source, replace=replace
            )
        try:
            summary = asyncio.run(_with_storage(url, work))
        except BackupError as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
    done = "backed up" if command == "create" else "restored"
    print(
        f"{done}: {summary.tables} tables, {summary.rows} rows, {summary.assets} assets"
        f" (schema {summary.revision})",
        file=sys.stderr,  # stdout may be the archive
    )
    return 0


async def _with_storage(
    url: str, work: Callable[[AsyncEngine, AssetStorage], Awaitable[BackupSummary]]
) -> BackupSummary:
    engine = create_engine(url)
    assets = create_asset_storage(Settings())
    await assets.open()
    try:
        return await work(engine, assets)
    finally:
        await assets.close()
        await engine.dispose()


async def _measure(url: str, entities: int, minutes: float) -> int:
    settings = Settings()
    scenario = Scenario(entities=entities, seconds=round(minutes * 60))
    print(f"simulating {scenario.seconds} s of {entities} entities...", file=sys.stderr)
    result = await measure(url, scenario)
    day = 86_400
    kept = {
        "position_history": settings.history_positions_retention.total_seconds() / day,
        "entity_history": settings.history_states_retention.total_seconds() / day,
        "event_history": settings.history_events_retention.total_seconds() / day,
        "hourly_totals": settings.history_totals_retention.total_seconds() / day,
    }
    kinds = {k: d.total_seconds() / day for k, d in settings.history_kinds_retention.items()}
    print(report(result, kept, kinds))
    return 0


async def _users(url: str, args: argparse.Namespace) -> int:
    engine = create_engine(url)
    directory = Directory(session_factory(engine))
    try:
        if args.command == "list":
            for info in await directory.list_users():
                flags = " ".join(
                    flag
                    for flag, on in (
                        ("admin", info.is_admin),
                        ("inactive", not info.is_active),
                        ("must-change", info.password_change_required),
                    )
                    if on
                )
                sso = [f"sso:{name}" for name in info.identity_providers]
                flags = " ".join(flag for flag in (flags, *sso) if flag)
                teams = ", ".join(team.name for team in info.teams)
                print(f"{info.username:<24} {info.email or '-':<32} {flags:<14} {teams}")
            return 0
        password = _read_password(args.password_stdin)
        if args.command == "create":
            created = await directory.create_user(
                username=args.username,
                password=password,
                email=args.email,
                display_name=args.display_name,
                is_admin=args.admin,
                must_change=args.must_change,
            )
            print(f"created {created.username}")
            return 0
        user = await directory.find_login(args.username, "username")
        if user is None:
            print(f"error: no active user {args.username!r}", file=sys.stderr)
            return 1
        await directory.set_password(user.id, password, actor=None, must_change=args.must_change)
        print(f"password of {user.username} changed")
        return 0
    finally:
        await engine.dispose()


def _map_build(site_dir: Path, out: Path | None, *, glb: bool) -> int:
    try:
        manifest, files = load_site_directory(site_dir)
        build = SitePipeline().build(manifest, files)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"site {build.site} (source hash {build.source_hash[:12]})")
    for floor_id, floor in build.floors.items():
        kinds = Counter(p.kind for p in floor.scene.primitives)
        summary = ", ".join(f"{count} {kind}" for kind, count in sorted(kinds.items()))
        print(f"  floor {floor_id}: {summary}")
        for zone in floor.zones:
            print(f"    zone {zone.id} ({zone.type})")
        for warning in floor.warnings:
            print(f"    warning: {warning}")
        if floor.skipped:
            left = ", ".join(f"{count} {reason}" for reason, count in floor.skipped.items())
            print(f"    left out: {left}")
        if out is not None:
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{floor_id}.scene.json").write_text(floor.scene.model_dump_json(indent=2))
            if glb:
                (out / f"{floor_id}.scene.glb").write_bytes(scene_to_glb(floor.scene))
    return 0


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("Password: ")
    if getpass.getpass("Repeat: ") != first:
        raise WeakPasswordError("the passwords do not match")
    return first


if __name__ == "__main__":
    raise SystemExit(main())
