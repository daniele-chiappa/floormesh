"""The running backend: core services, persistence and connectors, wired together.

One `Runtime` per process. It owns the live state, so the backend runs as a
single process for now (ADR-0005).
"""

import asyncio
import contextlib
import os
import secrets
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Final

import httpx
import structlog
from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from floormesh.aas.package import Shell
from floormesh.aas.service import ShellService
from floormesh.aas.store import ShellStore
from floormesh.agent.gateway import AgentGateway
from floormesh.agent.proposals import PersonRefs, Proposals
from floormesh.agent.service import WebSocketAgentService
from floormesh.agent.store import ConversationStore
from floormesh.agent.tokens import AgentTokens
from floormesh.alarms.channels import Deliveries
from floormesh.alarms.config import AlarmsFile
from floormesh.alarms.engine import AlarmEngine, entity_alarms
from floormesh.alarms.escalation import Dispatcher, Escalator
from floormesh.alarms.evacuation import EvacuationService
from floormesh.alarms.lifecycle import AlarmService
from floormesh.alarms.models import AlarmRuleSpec
from floormesh.alarms.sirens import SirenController, fault_rule
from floormesh.alarms.store import AlarmStore
from floormesh.auth import oidc
from floormesh.auth.changes import AccessChanges
from floormesh.auth.delegated import DelegatedLogin
from floormesh.auth.directory import Directory
from floormesh.auth.issuers import JwtIssuer, JwtIssuers
from floormesh.auth.providers import LocalPasswordProvider
from floormesh.auth.service import AuthService
from floormesh.auth.sessions import SessionStore
from floormesh.auth.throttle import LoginThrottle
from floormesh.auth.tokens import TokenStore
from floormesh.capacity import CapacityReport, LoadCounters, LoadMonitor, calibrate
from floormesh.connectors.backfill import BackfillReport, backfill
from floormesh.connectors.base import AssignmentEntry, CommandOutcome, CommandsUnsupportedError
from floormesh.connectors.elevators import SharedLifts
from floormesh.connectors.manager import ConnectorConfigError, ConnectorManager, ConnectorsFile
from floormesh.connectors.opcua.certificates import (
    CertificateStore,
    DatabaseCertificates,
    MemoryCertificates,
    certificate_host,
)
from floormesh.connectors.outbox import ConnectorOutbox
from floormesh.connectors.registry import ConnectorRegistry
from floormesh.connectors.service import ConnectorService
from floormesh.connectors.simulator import SimulatorConnector
from floormesh.connectors.store import ConnectorStore
from floormesh.core.aio import finish
from floormesh.core.bus import EventBus
from floormesh.core.containment import anchor
from floormesh.core.entity import Entity, EntityAlarm
from floormesh.core.events import EVENT_TYPES, AttendanceEvent, EntityRemoved, EntityUpdated
from floormesh.core.history import (
    HistoryPolicy,
    HistoryRecorder,
    HistorySink,
    InMemoryHistorySink,
)
from floormesh.core.ingest import Ingestor
from floormesh.core.locations import Location, LocationIndex
from floormesh.core.places import PlaceTree
from floormesh.core.recorders import EventRecorder, InMemoryRecords, RecordSink, StateRecorder
from floormesh.core.shifts import Schedule, ShiftCalendar, ShiftsFile
from floormesh.core.state import EntityStore
from floormesh.core.timeline import HistoryReader, InMemoryHistory, past_entity, rebuild
from floormesh.core.types import utc_now
from floormesh.core.zones import ZoneEngine
from floormesh.emulators.opcua import OpcUaEmulator
from floormesh.energy.backfill import backfill_totals
from floormesh.energy.indicators import EnergyFile
from floormesh.integrations.caller import IntegrationCaller
from floormesh.integrations.models import Integration, IntegrationResult
from floormesh.integrations.service import IntegrationService
from floormesh.integrations.store import IntegrationStore
from floormesh.links.routing import Obstacles, obstacles_of
from floormesh.links.service import LinkSeedFile, LinkService
from floormesh.live.access import LiveServices, ViewAccess
from floormesh.live.actions import ActionService
from floormesh.live.cables import CableService
from floormesh.live.drafts import DraftFollowers, touched
from floormesh.live.heatmap import Heatmaps
from floormesh.live.hub import LiveConfig, LiveHub
from floormesh.live.messages import MessageService
from floormesh.live.moves import MoveService, RateLimit
from floormesh.live.privacy import pseudonym_key
from floormesh.live.protocol import WsDraft
from floormesh.mapping.jobs import JobLimits, Jobs
from floormesh.mapping.locations import locations_of
from floormesh.mapping.navigation import WALKWAY
from floormesh.mapping.primitives import ModelPrimitive, OpeningPrimitive
from floormesh.mapping.sitedir import load_site_directory
from floormesh.oee.backfill import EmulatedMachine, emulated
from floormesh.oee.engine import OeeEngine, Producing
from floormesh.oee.service import OeeService
from floormesh.oee.stops import InMemoryStops, PostgresStops, StopsSink
from floormesh.openings.elevators import ElevatorService, Shafts, shafts_of
from floormesh.openings.service import OpeningService
from floormesh.people.assigned import AssignedNow
from floormesh.people.assignment_service import AssignmentService, Site
from floormesh.people.assignment_store import AssignmentStore
from floormesh.people.service import PeopleService
from floormesh.people.store import PeopleStore
from floormesh.settings import DEVELOPMENT_SECRETS, Settings
from floormesh.stations.attendance import CLOCK_KINDS, AttendanceService
from floormesh.stations.service import SOURCE as STATION_SOURCE
from floormesh.stations.service import StationService
from floormesh.storage.assets import AssetStorage, FilesystemAssetStorage, create_asset_storage
from floormesh.storage.audit import ReplayAudit
from floormesh.storage.database import create_engine, session_factory
from floormesh.storage.history import (
    PostgresHistoryReader,
    PostgresHistorySink,
    PostgresRecords,
    history_is_empty,
)
from floormesh.storage.migrate import current_revision, head_revision
from floormesh.storage.partitions import HistoryPartitions
from floormesh.storage.totals import PostgresTotals
from floormesh.telemetry import Telemetry
from floormesh.views.errors import ConflictError
from floormesh.views.location_states import LocationStateService
from floormesh.views.manual import ManualEntityService, SeedFile
from floormesh.views.maps import DraftChange, MapService
from floormesh.views.navigation import NavigationService
from floormesh.views.shares import ShareService
from floormesh.views.views import ViewService, parse_spec
from floormesh.views.widgets import WidgetService
from floormesh.widgets.cards import CardEngine
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.metrics import MetricsEngine
from floormesh.widgets.presence import PresenceWatcher
from floormesh.widgets.probes import ProbeRunner
from floormesh.widgets.registry import WidgetRegistry
from floormesh.widgets.totals import MAX_SPREAD, InMemoryTotals, TotalsEngine, TotalsSink, hour_of
from floormesh.yamlio import load_yaml

log = structlog.get_logger(__name__)

DERIVED: Final = frozenset({("metrics",), ("alarm",)})
"""Changes the server makes itself: nothing for metrics to observe."""


class SchemaOutOfDateError(RuntimeError):
    pass


class UnsafeSettingsError(RuntimeError):
    """Settings a production server refuses to start with (`Settings.production_problems`)."""


class _LateAssignments:
    """Where connectors write assignments: the service, made after the connectors' manager
    (ADR-0041)."""

    def __init__(self, service: Callable[[], AssignmentService | None]) -> None:
        self._service = service

    async def push(self, source: str, entries: Sequence[AssignmentEntry]) -> list[str]:
        service = self._service()
        if service is None:
            return ["assignments need a database"]
        return await service.push(source, entries)


class _LateShells:
    """Where connectors keep shells: the service, made after the connectors' manager
    (ADR-0049)."""

    def __init__(self, service: Callable[[], ShellService | None]) -> None:
        self._service = service

    async def sync(self, shells: Sequence[Shell], source: str) -> list[str]:
        service = self._service()
        if service is None:
            raise ConnectionError("shells need a database")
        return await service.sync(shells, source)


class Runtime:
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        engine: AsyncEngine | None = None,
        assets: AssetStorage | None = None,
        registry: ConnectorRegistry | None = None,
        history_sink: HistorySink | None = None,
        widgets: WidgetRegistry | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.settings = settings or Settings.model_construct()
        self.clock = clock
        self.engine = engine
        self.started = False
        """Up and running: every part started (`/ready`)."""
        self.started_at: datetime | None = None
        self.capacity: CapacityReport | None = None
        """What the server can carry on this machine, measured at start (ADR-0033)."""
        self.sessions: async_sessionmaker[AsyncSession] | None = (
            session_factory(engine) if engine is not None else None
        )
        self.assets = assets or FilesystemAssetStorage(Settings.model_fields["assets_path"].default)
        self.retention = self.settings.history_retention()
        self.history_partitions = (
            HistoryPartitions(self.sessions, clock=clock) if self.sessions is not None else None
        )
        if history_sink is None:
            history_sink = (
                PostgresHistorySink(self.sessions, self.history_partitions)
                if self.sessions is not None
                else InMemoryHistorySink()
            )
        self.history_sink = history_sink
        self.bus = EventBus()
        self.store = EntityStore()
        self.zones = ZoneEngine()
        self.places = PlaceTree(())
        self.locations = LocationIndex()
        """Storage locations of every published map (ADR-0040)."""
        """The zones' tree of places (ADR-0025), as the published maps resolve it."""
        self.history = HistoryRecorder(
            history_sink,
            HistoryPolicy(
                min_interval=self.settings.history_positions_every,
                retention=self.retention.positions,
            ),
            clock=clock,
        )
        # States and events (ADR-0023), in the same database as positions.
        self.records: RecordSink = (
            PostgresRecords(self.sessions, self.history_partitions)
            if self.sessions is not None
            else InMemoryRecords()
        )
        self.history_reader: HistoryReader | None = (
            PostgresHistoryReader(self.sessions)
            if self.sessions is not None
            else InMemoryHistory(history_sink, self.records)
            if isinstance(history_sink, InMemoryHistorySink)
            and isinstance(self.records, InMemoryRecords)
            else None
        )
        """The history read back, for replays (ADR-0023)."""

        self.heatmaps = (
            Heatmaps(self.history_reader, now=clock) if self.history_reader is not None else None
        )
        self.replay_audit = (
            ReplayAudit(self.sessions, clock=clock) if self.sessions is not None else None
        )
        """Who replays people as they are (ADR-0023)."""
        self.states = StateRecorder(
            self.records,
            attributes=self._recorded_attributes,
            numbers_every=self._numbers_every,
            current=self.store.get,
            clock=clock,
        )
        self.events = EventRecorder(self.records, kind_of=self._kind_of)
        self.elevators = ElevatorService(self.store)
        """Elevator cars in their shafts, and the landing doors they open (ADR-0064)."""
        self.ingestor = Ingestor(
            store=self.store,
            bus=self.bus,
            zones=self.zones,
            history=self.history,
            states=self.states,
            clock=clock,
            places=self.elevators.place,
        )
        self.navigation = NavigationService()
        """Walking routes on the published floors (ADR-0028), once maps are loaded."""
        self.location_states: LocationStateService | None = (
            LocationStateService(self.sessions, self.locations, self.bus, clock)
            if self.sessions is not None
            else None
        )
        """What warehouse systems say of the storage locations (ADR-0040)."""
        self.outbox: ConnectorOutbox | None = (
            ConnectorOutbox(self.sessions, clock=clock) if self.sessions is not None else None
        )
        """What outbound connectors deliver at least once (ADR-0042)."""
        self.certificates: CertificateStore = (
            DatabaseCertificates(
                self.sessions,
                self.settings.secret_key.get_secret_value().encode(),
                certificate_host(self.settings.public_url),
                clock=clock,
            )
            if self.sessions is not None and self.settings.secret_key is not None
            else MemoryCertificates(certificate_host(self.settings.public_url), clock=clock)
        )
        """FloorMesh's certificate as an OPC UA application (ADR-0054): kept in the
        database, with a secret key to encrypt its key; made at each start otherwise."""
        self.connectors = ConnectorManager(
            registry or ConnectorRegistry.discover(),
            ingestor=self.ingestor,
            bus=self.bus,
            clock=clock,
            navigation=self.navigation,
            locations=self.location_states,
            outbox=self.outbox,
            assignments=_LateAssignments(lambda: self.assignments),
            shells=_LateShells(lambda: self.shells),
            certificates=self.certificates,
            lifts=SharedLifts(),
        )
        self.connector_service: ConnectorService | None = (
            ConnectorService(
                ConnectorStore(self.sessions),
                self.connectors.registry,
                manager=self.connectors,
                outbox=self.outbox,
            )
            if self.sessions is not None
            else None
        )
        """Connector instances in the database (ADR 0032); without one, the file only."""
        self.integration_caller = IntegrationCaller(environ=os.environ)
        self.integration_service: IntegrationService | None = (
            IntegrationService(IntegrationStore(self.sessions), self.integration_caller, self.store)
            if self.sessions is not None
            else None
        )
        """HTTP integrations (ADR-0036): their definitions need a database."""
        self.people: PeopleService | None = (
            PeopleService(PeopleStore(self.sessions), self.store)
            if self.sessions is not None
            else None
        )
        """The registry of people (ADR-0041)."""
        self.widgets = widgets or WidgetRegistry.load(
            [self.settings.widgets_dir] if self.settings.widgets_dir is not None else []
        )
        self._system_widgets = self.widgets.packages()
        """Packages on disk; published widgets of the database replace them (ADR-0018)."""
        self.widget_engine = WidgetEngine(self.widgets, self.store, self.bus, clock=clock)
        self.shifts = ShiftCalendar()
        """The site's shifts and planned stops, by place (ADR-0026)."""
        self.energy = EnergyFile()
        """The site's energy indicators (`FLOORMESH_ENERGY_FILE`, ADR-0048)."""
        assignment_store = AssignmentStore(self.sessions) if self.sessions is not None else None
        self.assigned: AssignedNow | None = (
            AssignedNow(assignment_store, self.ingestor, self.bus, clock=clock)
            if assignment_store is not None
            else None
        )
        """Who is assigned to what now: the entities' `assigned` (ADR-0041)."""
        self.assignments: AssignmentService | None = (
            AssignmentService(
                assignment_store,
                self.people,
                Site(
                    entities=self.store,
                    membership=self.zones.membership,
                    widgets=self.widget_engine,
                    places=lambda: self.places,
                    schedule_of=self.schedule_of,
                    place_schedule=self.place_schedule,
                    default_schedule=lambda: self.shifts.schedule(()),
                ),
                bus=self.bus,
                clock=clock,
                on_change=self.assigned.changed,
            )
            if assignment_store is not None and self.people is not None and self.assigned
            else None
        )
        """Who is assigned to what, and when (ADR-0041)."""
        if self.people is not None and self.assigned is not None:
            self.people.on_remove = self.assigned.changed  # their assignments go with them
        if self.people is not None and self.assignments is not None:
            self.people.removing = self.assignments.person_removed
        self.metrics = MetricsEngine(
            self.widgets,
            self.store,
            self.ingestor.set_metrics,
            schedule_of=self.schedule_of,
            extra=lambda entity_id, now: self.oee.live(entity_id, now),
        )
        """Numbers derived from entities' data over time, as their widgets say (ADR-0026)."""
        totals_sink: TotalsSink = (
            PostgresTotals(
                self.sessions, self.history_partitions, lambda: self.shifts.file.timezone
            )
            if self.sessions is not None and self.history_partitions is not None
            else InMemoryTotals()
        )
        if isinstance(totals_sink, PostgresTotals) and self.history_partitions is not None:
            self.history_partitions.after_prune["hourly_totals"] = totals_sink.prune_days
        self.totals = TotalsEngine(
            lambda entity: self.widget_engine.registry.match(entity).spec.totals,
            totals_sink,
            seen=self.ingestor.last_seen.get,
            current=self.store.get,
            clock=clock,
        )
        """Counters' growth by the hour, kept for years (ADR-0048)."""
        self.oee = OeeEngine(self._producing_of, self.schedule_of)
        """The time entities spend in each state, by the hour, for their OEE (ADR-0055)."""
        self.stops: StopsSink = (
            PostgresStops(self.sessions) if self.sessions is not None else InMemoryStops()
        )
        """The stops of entities that produce, one by one (ADR-0055)."""
        self.presence = PresenceWatcher(
            self.store,
            self.ingestor,
            lambda entity: self.widget_engine.registry.match(entity).spec.presence,
            self.schedule_of,
            clock=clock,
        )
        """Entities silent past their widget's `offline_after` go offline (ADR-0037)."""
        self.widget_engine.listeners.append(self.events.widget_event)
        self.access_changes = AccessChanges()
        """Whose access changed, for the live hub to check at once (DS3)."""
        self.identity_http: httpx.AsyncClient | None = None
        """How identity providers are reached, when there are some (ADR 0030)."""
        self.auth = self._auth(self.sessions, clock) if self.sessions is not None else None
        self.maps: MapService | None = None
        self.views: ViewService | None = None
        self.manual: ManualEntityService | None = None
        """Entities people place and move (`None` without a database)."""
        self.links: LinkService | None = None
        self.openings = OpeningService(
            self.ingestor, self.bus, clock=clock, elevators=self.elevators
        )
        self.stations = StationService(self.ingestor, self.bus, self.widgets, clock=clock)
        """Shop-floor devices drawn on the maps, as live entities (ADR-0025)."""
        self.attendance = AttendanceService(
            self.bus, clock=clock, max_presence=self.settings.attendance_max_presence
        )
        """Badges in and out at time clocks, and who is in, by place (ADR-0025)."""
        self.evacuation = EvacuationService(
            self.bus,
            self.store,
            self.navigation,
            present=lambda: self.attendance.present,
            places_of=lambda entity_id: self.places.holding(self.zones.membership(entity_id)),
            places=lambda: self.places,
            names=lambda badge: self.people.name_of(badge) if self.people is not None else None,
            clocked_in=self.attendance.since,
            check_out=self.attendance.check_out,
            clock=clock,
        )
        """Evacuations and their roll call (ADR-0028)."""
        """Doors, gates and windows of the published maps, as live entities (ADR-0022)."""
        """Cables between entities (ADR-0021; `None` without a database)."""
        self.alarm_store: AlarmStore | None = None
        self.alarms: AlarmEngine | None = None
        """Alarm rules watched, occurrences raised (ADR-0027; `None` without a database)."""
        self.alarm_config = AlarmsFile()
        """The alarms' notification channels and escalation (`FLOORMESH_ALARMS_FILE`)."""
        self.escalator: Escalator | None = None
        self.dispatcher: Dispatcher | None = None
        """Notifications delivered from the outbox, at least once."""
        self.sirens: SirenController | None = None
        """Sirens sounded by alarms (`sirens` in the alarms file)."""
        self._alarm_marks: dict[str, EntityAlarm] = {}
        self.shares: ShareService | None = None
        self.shells: ShellService | None = None
        """Asset Administration Shells beside entities (ADR-0049; `None` without a database)."""
        self.widget_studio: WidgetService | None = None
        """Widgets defined in the web client (ADR-0018; `None` without a database)."""
        if self.sessions is not None:
            self.maps = MapService(
                self.sessions,
                self.assets,
                max_file_size=self.settings.max_upload_mb * 1024 * 1024,
                widgets=lambda: self.widgets.ids,
                jobs=Jobs(
                    JobLimits(
                        seconds=self.settings.build_timeout.total_seconds(),
                        memory_mb=self.settings.build_memory_mb,
                        workers=self.settings.build_workers,
                    )
                ),
                clock=clock,
            )
            self.views = ViewService(
                self.sessions,
                self.maps,
                kind_of=self._kind_of,
            )
            self.maps.views_on = self.views.views_on
            self.manual = ManualEntityService(
                self.sessions,
                self.ingestor,
                self.store,
                self.bus,
                accepts_manual_positions=self.connectors.accepts_manual_positions,
                clock=clock,
            )
            self.links = LinkService(
                self.sessions, self.store, self.bus, clock=clock, heights=self._slot_height
            )
            self.shares = ShareService(self.sessions, self.views, clock=clock)
            self.shells = ShellService(
                ShellStore(self.sessions),
                self.assets,
                self.store.snapshot,
                max_bytes=self.settings.max_upload_mb * 1024 * 1024,
            )
            self.alarm_store = AlarmStore(self.sessions)
            self.alarms = AlarmEngine(
                self.alarm_store,
                self.bus,
                self.store,
                self.widget_engine,
                membership=self.zones.membership,
                places=lambda: self.places,
                schedule_of=self.schedule_of,
                place_schedule=self.place_schedule,
                present=self.present_by_place,
                placed=lambda entity: anchor(self.store, entity),
                system_rules=self._system_alarm_rules,
            )
            self.sirens = SirenController(
                self.alarms,
                self.bus,
                self.store,
                membership=self.zones.membership,
                places=lambda: self.places,
                placed=lambda entity: anchor(self.store, entity),
                config=lambda: self.alarm_config,
                command=self._command,
                clock=clock,
                evacuating=lambda: self.evacuation.active,
            )
            self.escalator = Escalator(
                self.alarm_store, self.alarms, self.bus, lambda: self.alarm_config
            )
            self.dispatcher = Dispatcher(
                self.alarm_store, lambda: self.alarm_config, Deliveries(), clock=clock
            )
            self.widget_studio = WidgetService(
                self.sessions,
                self.assets,
                {package.id: package for package in self._system_widgets},
                maps=self.maps,
                views=self.views,
                drawn=self._drawn_by,
                clock=clock,
            )
            self.maps.on_published_change(self.reload_zones)
            self.maps.on_published_change(self.reload_floors)
            if self.location_states is not None:  # after the locations' index
                self.maps.on_published_change(self.location_states.load)
            self.navigation.maps = self.maps
            self.maps.on_published_change(self.navigation.refresh)
            self.widget_studio.on_published_change(self.reload_widgets)
        services = self._live_services()
        self._pseudonyms = pseudonym_key(self._secret())
        self.view_access = (
            ViewAccess(
                services,
                self._pseudonyms,
                places=lambda: self.places,
                people_names=self._person_name,
            )
            if services is not None
            else None
        )
        """Access to views for live data (WebSocket and GraphQL); `None` without a database."""
        self.replay_rate = RateLimit(limit=120, window=60.0)
        """Replay chunks and events per user or share link a minute (ADR-0023)."""
        self.moves = (
            MoveService(
                self.view_access,
                self.manual,
                self.store,
                self.zones,
                self.widget_engine,
                clock=clock,
                links=self.links,
            )
            if self.view_access is not None and self.manual is not None
            else None
        )
        """Placing and moving entities by hand in views (ADR-0017)."""
        self.alarm_service = (
            AlarmService(
                self.view_access,
                self.alarm_store,
                self.alarms,
                self.bus,
                self.store,
                self.zones,
                self.widget_engine,
                lambda: self.places,
                clock=clock,
            )
            if self.view_access is not None
            and self.alarm_store is not None
            and self.alarms is not None
            else None
        )
        """What people do with alarms and their rules (ADR-0027; `None` without a database)."""
        self.actions = (
            ActionService(
                self.view_access,
                self.store,
                self.zones,
                self.widget_engine,
                self.ingestor,
                manual=self.manual,
                commands=self._command,
                integrations=self.integration_service,
                post=self.bus.publish,
                sessions=self.sessions,
            )
            if self.view_access is not None
            else None
        )
        """The actions widgets offer on entities, through views (ADR-0025): they may call
        integrations (ADR-0036)."""
        self.messages = (
            MessageService(
                self.view_access,
                self.store,
                self.zones,
                self.widget_engine,
                self.bus.publish,
                self.history_reader,
                clock=clock,
            )
            if self.view_access is not None
            else None
        )
        """Entities' messages and their journals, through views (iteration 11, DN4)."""
        self.oee_service = (
            OeeService(
                self.view_access,
                self.store,
                self.zones,
                self.widget_engine,
                self.oee,
                self.stops,
                clock=clock,
                sessions=self.sessions,
            )
            if self.view_access is not None
            else None
        )
        """Entities' stops, and their reasons given afterwards, through views (ADR-0055)."""
        self.probes = ProbeRunner(
            self.bus,
            lambda entity: self.widget_engine.registry.match(entity).spec.probes,
            self.integration_call,
            self.bus.publish,
            self._probe_attributes if self.actions is not None else None,
            clock=clock,
        )
        """Integrations called about entities when their widgets' probes say (DN5)."""
        self.cards = CardEngine(
            self.store,
            self.bus,
            self.ingestor,
            self.integration_call if self.integration_service is not None else None,
            clock=clock,
        )
        """Cards' values, from their sources (ADR-0038)."""
        self.cables = (
            CableService(self.view_access, self.links, self.store, self.zones, self.widget_engine)
            if self.view_access is not None and self.links is not None
            else None
        )
        """Cables through views (ADR-0021)."""
        self.drafts = DraftFollowers()
        """Editors following their maps' drafts (iteration 16)."""
        self.live = LiveHub(
            drafts=self.drafts,
            store=self.store,
            zones=self.zones,
            bus=self.bus,
            widgets=self.widget_engine,
            access=self.view_access,
            cables=self.links,
            alarms=self.alarm_service,
            locations=self.location_states,
            config=LiveConfig(
                tick=self.settings.ws_tick.total_seconds(),
                revalidate=self.settings.ws_revalidate_interval.total_seconds(),
                max_per_share=self.settings.ws_max_connections_per_share,
                max_per_user=self.settings.ws_max_connections_per_user,
                subscribe_rate=self.settings.ws_subscribe_rate,
                max_sessions=self.settings.ws_max_sessions,
            ),
        )
        if self.maps is not None and self.views is not None and self.shares is not None:
            self.maps.on_published_change(self.live.maps_changed)  # after the zones reload
            self.maps.on_draft_change(self._draft_changed)
            self.views.on_change(self.live.view_changed)
            self.shares.on_revoke(self.live.link_revoked)
        self.access_changes.subscribe(self.live.access_changed)
        self.proposals = self._proposals()
        """What the agent proposes in live views, carried out on the person's yes (ADR-0073)."""
        self.agent = self._agent()
        """The agent in the map editor (ADR-0071; `None` without a database)."""
        self.telemetry = Telemetry()
        """What the backend is doing, for `/metrics` (DO1)."""
        self.live.on_tick = lambda seconds: self.telemetry.observe("live", seconds)
        if self.maps is not None:
            self.maps.on_job = self.telemetry.map_job
        self.load = LoadMonitor(
            self._load_counters, lambda: self.capacity, observe_lag=self.telemetry.lag.observe
        )
        """How much of its capacity the server carries now (ADR-0033)."""
        self.live.busy = self.load.refusing  # new live views wait while messages coalesce
        self.telemetry.watch(self)
        self._tasks: list[asyncio.Task[None]] = []

    def _drawn_by(self, widget_id: str) -> int:
        """How many live entities the widget draws now."""
        return sum(1 for e in self.store.snapshot() if self.widgets.match(e).id == widget_id)

    def _secret(self) -> bytes:
        if self.settings.secret_key is not None:
            return self.settings.secret_key.get_secret_value().encode()
        log.warning(
            "FLOORMESH_SECRET_KEY is not set: pseudonyms in anonymized views change on restart"
        )
        return secrets.token_bytes(32)

    def _live_services(self) -> LiveServices | None:
        if self.auth is None or self.maps is None or self.views is None or self.shares is None:
            return None
        return LiveServices(auth=self.auth, maps=self.maps, views=self.views, shares=self.shares)

    def _proposals(self) -> Proposals | None:
        if self.auth is None or self.view_access is None:
            return None
        return Proposals(
            principal_of=self.auth.directory.principal,
            access=self.view_access,
            alarms=self.alarm_service,
            actions=self.actions,
            oee=self.oee_service,
            assignments=self.assignments,
            refs=PersonRefs(self._pseudonyms, self.people),
            wait=self.settings.agent_proposal_wait,
            clock=self.clock,
        )

    def _agent(self) -> AgentGateway | None:
        if self.sessions is None or self.maps is None or self.auth is None:
            return None
        if self.auth.agents is None:
            return None
        settings, service = self.settings, None
        if settings.agent_url is not None and settings.agent_secret is not None:
            if settings.mcp_enabled:
                service = WebSocketAgentService(
                    settings.agent_url, settings.agent_secret.get_secret_value()
                )
            else:
                log.warning("the agent is off: it needs the MCP server (FLOORMESH_MCP_ENABLED)")
        return AgentGateway(
            settings=settings,
            store=ConversationStore(self.sessions, clock=self.clock),
            tokens=self.auth.agents,
            maps=self.maps,
            auth=self.auth,
            service=service,
            views=self.views,
            drafts=self.drafts,
            proposals=self.proposals,
            clock=self.clock,
        )

    def _auth(
        self, sessions: async_sessionmaker[AsyncSession], clock: Callable[[], datetime]
    ) -> AuthService:
        settings = self.settings
        directory = Directory(sessions, clock=clock, changes=self.access_changes)
        if settings.oidc_providers or any(i.jwks_url or i.login for i in settings.jwt_issuers):
            self.identity_http = oidc.http_client()
        issuers = [
            JwtIssuer(issuer, self.identity_http, clock=clock) for issuer in settings.jwt_issuers
        ]
        return AuthService(
            directory=directory,
            sessions=SessionStore(
                sessions,
                idle_timeout=settings.session_idle_timeout,
                max_age=settings.session_max_age,
                clock=clock,
                changes=self.access_changes,
            ),
            providers=[
                LocalPasswordProvider(
                    directory,
                    settings.auth_login_field,
                    admins_only=settings.auth_local_sign_in == "administrators",
                )
            ],
            throttle=LoginThrottle(
                max_failures=settings.login_max_failures,
                window=settings.login_failure_window,
                clock=clock,
            ),
            login_field=settings.auth_login_field,
            identity_providers=[
                oidc.OidcProvider(provider, self.identity_http, clock=clock)
                for provider in settings.oidc_providers
                if self.identity_http is not None
            ],
            sign_ins=oidc.SignIns(clock=clock),
            local_sign_in=settings.auth_local_sign_in,
            tokens=TokenStore(sessions, clock=clock, changes=self.access_changes),
            agents=AgentTokens(sessions, directory, clock=clock),
            issuers=JwtIssuers(issuers) if issuers else None,
            delegates=[
                DelegatedLogin(issuer, issuer.settings.login, self.identity_http)
                for issuer in issuers
                if issuer.settings.login is not None and self.identity_http is not None
            ],
            clock=clock,
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "Runtime":
        engine = (
            create_engine(settings.database_url.get_secret_value())
            if settings.database_url is not None
            else None
        )
        runtime = cls(settings=settings, engine=engine, assets=create_asset_storage(settings))
        if settings.connectors_file is not None and runtime.connector_service is None:
            runtime.connectors.configure(ConnectorsFile.load(settings.connectors_file))
            log.info("connectors configured", file=str(settings.connectors_file))
        if settings.shifts_file is not None:
            runtime.shifts = ShiftCalendar(ShiftsFile.load(settings.shifts_file))
            log.info("shifts loaded", file=str(settings.shifts_file))
        if settings.energy_file is not None:
            runtime.energy = EnergyFile.load(settings.energy_file)
            log.info(
                "energy indicators loaded",
                file=str(settings.energy_file),
                indicators=[i.id for i in runtime.energy.indicators],
            )
        if settings.alarms_file is not None:
            runtime.alarm_config = AlarmsFile.load(settings.alarms_file)
            log.info(
                "alarm channels loaded",
                file=str(settings.alarms_file),
                channels=[c.id for c in runtime.alarm_config.channels],
            )
        return runtime

    async def _draft_changed(self, change: DraftChange) -> None:
        t = change.touched
        elements = (
            touched(
                t.floor, added=t.added, changed=t.changed, removed=t.removed, shown=t.shown,
                hidden=t.hidden,
            )
            if t is not None
            else None
        )  # fmt: skip
        await self.drafts.changed(
            WsDraft(
                map=change.slug, change=change.change, etag=change.etag, by=change.by,
                via=change.via, at=change.at, elements=elements,
                agent=self.drafts.agent(change.slug),
            )
        )  # fmt: skip

    async def start(self) -> None:
        if self.settings.env == "production":
            problems = self.settings.production_problems()
            for problem in problems:
                log.error("unsafe for production", problem=problem)
            if problems:
                raise UnsafeSettingsError("; ".join(problems))
        if self.engine is not None:
            await self._check_schema(self.engine)
        else:
            log.warning("no database configured: history is kept in memory, sign-in is disabled")
        await self.assets.open()
        if self.maps is not None:
            self.maps.jobs.prepare()  # a process ready for the first map job
        if self.people is not None:
            await self.people.load()  # before the demo's is seeded
        await self._load_widgets()  # before seeding maps, whose fixtures name widgets
        if self.auth is not None:
            await self._prepare_users(self.auth)
        if self.connector_service is not None:
            await self._configure_connectors(self.connector_service)
        await self.reload_zones()
        await self.navigation.refresh()  # before connectors: simulated people walk routes
        self.events.listen(self.bus)  # before anything publishes
        await self.widget_engine.start()  # before connectors, so no event is missed
        await self.live.start()
        if self.manual is not None:
            await self.manual.load()  # before connectors: their assets may have been placed
            await self._seed_demo_entities()
        if self.links is not None:
            await self.links.load()  # once the manual entities, their usual ends, are there
        await self.reload_floors()
        if self.location_states is not None:
            await self.location_states.load()
        if self.assigned is not None:
            await self.assigned.refresh()  # once the stations are there
        if self.links is not None:
            await self._seed_demo_links()
        fresh = await self._history_is_empty()  # before anything is recorded
        self.attendance.start()  # before connectors: no badge is missed
        await self._restore_attendance()
        if self.alarms is not None:
            await self.alarms.load(self.clock())  # before connectors: no event is missed
        if self.settings.capacity_check:
            self.capacity = self._measure_capacity()  # before the connectors' load
        await self.connectors.start()
        if self.agent is not None:
            await self.agent.start()
        partitions = self.history_partitions
        self._tasks = [
            # With a database, the partitions' maintenance applies the retention.
            asyncio.create_task(
                self.history.run(prune_every=None if partitions else 3600.0), name="history"
            ),
            asyncio.create_task(self.states.run(), name="state-history"),
            asyncio.create_task(self.events.run(), name="event-history"),
            asyncio.create_task(self.connectors.watch(), name="connector-watchdog"),
        ]
        if self.outbox is not None:
            self._tasks.append(
                asyncio.create_task(self._prune_outbox(self.outbox), name="outbox-prune")
            )
        self._tasks.append(asyncio.create_task(self._prune_stops(), name="stops-prune"))
        if isinstance(self.totals.sink, PostgresTotals):
            self._tasks.append(
                asyncio.create_task(self._keep_days(self.totals.sink), name="daily-totals")
            )
        if partitions is not None:
            self._tasks.append(
                asyncio.create_task(partitions.run(self.retention), name="history-maintenance")
            )
        if self.location_states is not None:
            self._tasks.append(
                asyncio.create_task(self.location_states.run(), name="location-states")
            )
        if self.manual is not None:
            self._tasks.append(asyncio.create_task(self.manual.follow(), name="manual-positions"))
        if self.links is not None:
            self._tasks.append(asyncio.create_task(self.links.follow(), name="link-routes"))
        self._tasks.append(asyncio.create_task(self.openings.follow(), name="openings"))
        if self.assigned is not None:
            self._tasks.append(asyncio.create_task(self.assigned.run(), name="assigned"))
            self._tasks.append(asyncio.create_task(self.assigned.follow(), name="assigned-back"))
        self._tasks.append(asyncio.create_task(self.stations.follow(), name="stations"))
        self._tasks.append(asyncio.create_task(self._attendance(), name="attendance"))
        self._tasks.append(asyncio.create_task(self._confirm_zones(), name="zone-dwell"))
        self._tasks.append(asyncio.create_task(self._metrics(), name="metrics"))
        self._tasks.append(asyncio.create_task(self._totals(), name="totals"))
        self._tasks.append(asyncio.create_task(self.presence.run(), name="presence"))
        self._tasks.append(asyncio.create_task(self.probes.run(), name="probes"))
        self._tasks.append(asyncio.create_task(self.cards.run(), name="cards"))
        self._tasks.append(asyncio.create_task(self.load.run(), name="load"))
        if self.alarms is not None:
            self._tasks.append(asyncio.create_task(self._alarms(self.alarms), name="alarms"))
        if self.dispatcher is not None:
            self._tasks.append(
                asyncio.create_task(self._notifications(self.dispatcher), name="alarm-outbox")
            )
        backfill = self.settings.history_backfill
        if fresh and backfill > timedelta(0):
            self._tasks.append(
                asyncio.create_task(self._backfill_quietly(backfill), name="history-backfill")
            )
        totals_backfill = self.settings.history_totals_backfill
        if fresh and totals_backfill > timedelta(0):
            self._tasks.append(
                asyncio.create_task(
                    self._backfill_totals_quietly(totals_backfill), name="totals-backfill"
                )
            )
        if self.auth is not None:
            self._tasks.append(
                asyncio.create_task(self._purge_sessions(self.auth), name="session-purge")
            )
        self.started = True
        self.started_at = self.clock()

    async def _prepare_users(self, auth: AuthService) -> None:
        settings = self.settings
        password = settings.bootstrap_admin_password.get_secret_value()
        if (
            settings.env == "production"
            and password in DEVELOPMENT_SECRETS
            and not await auth.directory.has_users()
        ):
            raise UnsafeSettingsError(
                "the first administrator would get a development password: set"
                " FLOORMESH_BOOTSTRAP_ADMIN_PASSWORD (or its _FILE)"
            )
        await auth.directory.bootstrap_admin(
            username=settings.bootstrap_admin_username,
            password=password,
            email=settings.bootstrap_admin_email,
            # In production it was written into a file (a secret): its user chooses theirs.
            must_change=settings.env == "production",
        )
        if settings.demo_seed:
            created = await auth.directory.seed_demo(password)
            if created:
                log.info("demo users created", users=created)
            if settings.demo_site_dir is not None:
                await self._seed_demo_site(auth, settings.demo_site_dir)
        group_teams = [p.group_teams for p in settings.oidc_providers] + [
            i.group_teams for i in settings.jwt_issuers
        ]
        mapped = {team for mapping in group_teams for teams in mapping.values() for team in teams}
        if missing := sorted(mapped - {team.name for team in await auth.directory.list_teams()}):
            log.warning("group_teams names teams that do not exist: create them", teams=missing)

    async def _configure_connectors(self, service: ConnectorService) -> None:
        """The file's instances into the database (checked as a whole: a problem refuses
        the start), then every enabled instance of the database built (ADR 0032)."""
        path = self.settings.connectors_file
        if path is not None:
            file = ConnectorsFile.load(path)
            problems = [f"{i.id}: {p}" for i in file.connectors for p in service.check(i)]
            if problems:
                raise ConnectorConfigError("\n".join(problems))
            report = await service.store.sync_file(file)
            log.info(
                "connectors file read",
                file=str(path),
                added=report.added,
                updated=report.updated,
                removed=report.removed,
            )
            for instance_id in report.ignored:
                log.warning(
                    "the connectors file's entry is ignored: the instance is managed in the"
                    " database",
                    connector=instance_id,
                )
        demo = self.settings.demo_site_dir if self.settings.demo_seed else None
        if path is not None and demo is not None:  # with the file's, the demo's own
            await self._seed_demo_connectors(service, demo)
        stored = await service.store.list_instances()
        if path is None and (kept := [i.definition.id for i in stored if i.managed_by == "file"]):
            log.warning(
                "instances of a connectors file stay read-only: FLOORMESH_CONNECTORS_FILE"
                " is not set",
                connectors=kept,
            )
        instances = tuple(info.definition for info in stored)
        self.connectors.configure(ConnectorsFile(connectors=instances), strict=False)
        log.info("connectors configured", instances=[i.id for i in instances if i.enabled])

    @staticmethod
    async def _seed_demo_connectors(service: ConnectorService, root: Path) -> None:
        """The demo's instances managed in the database (`connectors-database.yaml`),
        edited from the Connectors page, when the backend runs a connectors file: created
        if missing, so one deleted comes back at the next start (disable it instead)."""
        path = root / "connectors-database.yaml"
        if not path.is_file():
            return
        seed = ConnectorsFile.load(path)
        if problems := [f"{i.id}: {p}" for i in seed.connectors for p in service.check(i)]:
            raise ConnectorConfigError("\n".join(problems))
        known = {info.definition.id for info in await service.store.list_instances()}
        for instance in seed.connectors:
            if instance.id not in known:
                await service.store.create(instance, None)
                log.info("seeded connector", connector=instance.id)

    async def _seed_demo_site(self, auth: AuthService, root: Path) -> None:
        if self.maps is None or self.views is None:
            return
        admin = next((u for u in await auth.directory.list_users() if u.is_admin), None)
        principal = await auth.directory.principal(admin.id) if admin else None
        if principal is None:
            return
        await self.maps.seed_directory(principal, root, title="Demo plant")
        # Its other maps (the production hall, iteration 9), each in a directory of its own.
        for folder, title in await asyncio.to_thread(_demo_sites, root):
            await self.maps.seed_directory(principal, folder, title=title)
        await self._seed_alarm_rules(root / "alarm-rules")
        await self._seed_integrations(root / "integrations")
        await self._seed_people(root / "people.csv")
        # Views the demo gained since it was first seeded are added too.
        for path in sorted((root / "views").glob("*.yaml")):
            spec = parse_spec(load_yaml(path.read_text(encoding="utf-8")))
            if await self.views.find(spec.id) is None:
                await self.views.create(principal, spec)
                log.info("seeded view", view=spec.id)

    async def _seed_integrations(self, folder: Path) -> None:
        """The demo's integrations (ADR-0036), created if missing."""
        service = self.integration_service
        if service is None:
            return
        known = {info.definition.id for info in await service.store.all()}
        for spec in await asyncio.to_thread(_demo_integrations, folder):
            if spec.id not in known:
                await service.store.create(spec, None)
                log.info("seeded integration", integration=spec.id)

    async def _seed_people(self, path: Path) -> None:
        """The demo's registry of people (ADR-0041), when the registry is empty."""
        if self.people is None or not self.people.empty:
            return
        try:
            data = await asyncio.to_thread(path.read_bytes)
        except FileNotFoundError:
            return
        report = await self.people.import_file(data, actor=None)
        log.info("seeded people", created=report.created, problems=len(report.problems))

    async def _seed_alarm_rules(self, folder: Path) -> None:
        """The demo's alarm rules (ADR-0027), created if missing: one deleted comes back at
        the next start (disable it instead)."""
        if self.alarm_store is None:
            return
        known = {rule.id for rule in await self.alarm_store.rules()}
        for spec in await asyncio.to_thread(_demo_rules, folder):
            if spec.id not in known:
                await self.alarm_store.create_rule(spec, None)
                log.info("seeded alarm rule", rule=spec.id)

    async def _seed_demo_entities(self) -> None:
        """The demo site's hand-placed entities (`entities.yaml`), created if missing."""
        root = self.settings.demo_site_dir
        if not self.settings.demo_seed or root is None or self.manual is None:
            return
        path = root / "entities.yaml"
        if not path.is_file() or self.auth is None:
            return
        seed = SeedFile.model_validate(load_yaml(path.read_text(encoding="utf-8")) or {})
        manifest = load_yaml((root / "site.yaml").read_text(encoding="utf-8")) or {}
        floors = [f.get("id") for f in manifest.get("floors", []) if isinstance(f, dict)]
        if not floors:
            return
        admin = next((u for u in await self.auth.directory.list_users() if u.is_admin), None)
        created = await self.manual.seed(admin.id if admin else None, seed.entities, str(floors[0]))
        if created:
            log.info("seeded manual entities", entities=created)

    async def _seed_demo_links(self) -> None:
        """The demo site's cables (`links.yaml`), created if missing."""
        root = self.settings.demo_site_dir
        if not self.settings.demo_seed or root is None or self.links is None or self.auth is None:
            return
        path = root / "links.yaml"
        if not path.is_file():
            return
        seed = LinkSeedFile.model_validate(load_yaml(path.read_text(encoding="utf-8")) or {})
        admin = next((u for u in await self.auth.directory.list_users() if u.is_admin), None)
        created = await self.links.seed(admin.id if admin else None, seed.links)
        if created:
            log.info("seeded links", links=created)

    async def _load_widgets(self) -> bool:
        """Draw with the system widgets and the published widgets of the database."""
        if self.widget_studio is None:
            return False
        custom = await self.widget_studio.published_packages()
        registry = WidgetRegistry.layered(self._system_widgets, custom)
        if registry.checksum == self.widgets.checksum:
            return False
        self.widgets = registry
        self.widget_engine.set_registry(registry)
        self.metrics.set_registry(registry)
        self.stations.set_registry(registry)
        log.info("widgets loaded", widgets=registry.ids, custom=sorted(p.id for p in custom))
        return True

    async def reload_widgets(self) -> None:
        """A widget was published, rolled back or deleted: redraw, and tell subscribers."""
        if await self._load_widgets():
            await self.live.widgets_changed(self.widgets.checksum)

    def _slot_height(self, device: Entity, container: Entity) -> float | None:
        """How high above its container a device is: the middle of its slot, when the
        container's model has slots (a cabinet's units, ADR-0022) and the device a `slot`."""
        slot, units = device.attributes.get("slot"), device.attributes.get("units")
        if isinstance(slot, bool) or not isinstance(slot, int | float) or slot < 1:
            return None
        if not float(slot).is_integer():
            return None
        slots = self.widget_engine.resolve(container).view3d.slots
        if slots is None:
            return None
        size = int(units) if isinstance(units, int | float) and not isinstance(units, bool) else 1
        return slots.origin[2] + (int(slot) - 1 + max(size, 1) / 2) * slots.pitch

    async def reload_floors(self) -> None:
        """Take the published floors in: route cables around their walls, racks and columns
        (ADR-0021), present their doors, gates and windows as entities (ADR-0022), place
        elevator cars in their shafts (ADR-0064), and index their storage locations
        (ADR-0040)."""
        if self.maps is None:
            return
        scenes = {}
        floor_maps = await self.maps.floor_maps()
        for floor, slug in floor_maps.items():
            try:
                scenes[floor] = await self.maps.scene(None, slug, floor)
            except Exception:
                log.warning("floor not loaded", floor=floor, map=slug, exc_info=True)

        def read() -> tuple[
            list[Location],
            dict[str, Obstacles],
            list[OpeningPrimitive],
            list[ModelPrimitive],
            Shafts,
        ]:
            """What the floors hold, in a thread: a plant's floor has a million primitives,
            which the event loop would otherwise go through while every live view waits."""
            primitives = [p for scene in scenes.values() for p in scene.primitives]
            return (
                [
                    location
                    for floor, scene in scenes.items()
                    for location in locations_of(scene, floor_maps[floor])
                ],
                {floor: obstacles_of(scene) for floor, scene in scenes.items()}
                if self.links is not None
                else {},
                [p for p in primitives if isinstance(p, OpeningPrimitive)],
                [p for p in primitives if isinstance(p, ModelPrimitive) and p.kind == "fixture"],
                shafts_of(scenes.values()),
            )

        locations, obstacles, openings, fixtures, shafts = await asyncio.to_thread(read)
        self.locations.replace(locations)
        log.info("locations loaded", locations=self.locations.count())
        if self.links is not None:
            rerouted = self.links.set_floors(scenes, obstacles)
            log.info("link floors loaded", floors=sorted(scenes), rerouted=len(rerouted))
        self.elevators.set_shafts(shafts)
        removed = self.openings.set_openings(openings)
        log.info("openings loaded", openings=len(openings), removed=len(removed))
        gone = self.stations.set_fixtures(fixtures)
        log.info("stations loaded", stations=len(self.stations.stations), removed=len(gone))

    async def _history_is_empty(self) -> bool:
        if self.sessions is not None:
            return await history_is_empty(self.sessions)
        sink = self.history_sink
        return isinstance(sink, InMemoryHistorySink) and not sink.samples

    async def _backfill_totals_quietly(self, duration: timedelta) -> None:
        """A demo's past of hourly totals (ADR-0048), made up from its simulators."""
        until = hour_of(self.clock())
        simulators = [
            (c.config.crew, c.config.meters)
            for c in self.connectors.connectors
            if isinstance(c, SimulatorConnector)
        ]
        try:
            written = await finish(
                backfill_totals(
                    self.totals.sink,
                    simulators,
                    (),
                    self.shifts.schedule(()),
                    since=until - duration,
                    until=until,
                    machines=self._emulated_machines(),
                    stops_sink=self.stops,
                )
            )
        except Exception:
            log.exception("the hourly totals could not be made up")
        else:
            log.info("hourly totals made up", rows=written, since=str(until - duration))

    def _emulated_machines(self) -> list[EmulatedMachine]:
        """A demo site's machines its OPC UA emulator serves (`emulators/opcua.yaml`): their
        past is made up with the rest (ADR-0055)."""
        root = self.settings.demo_site_dir
        path = root / "emulators" / "opcua.yaml" if root is not None else None
        if path is None or not path.is_file():
            return []
        try:
            return emulated(OpcUaEmulator.load(path))
        except (OSError, ValueError):
            log.warning("the emulated machines could not be read", path=str(path))
            return []

    async def _backfill_quietly(self, duration: timedelta) -> None:
        try:
            await self.backfill_history(duration)
        except Exception:
            log.exception("the history could not be made up")  # the live site goes on

    async def backfill_history(self, duration: timedelta) -> BackfillReport:
        """Make up `duration` of the past with the simulators (ADR-0023): the demo's history
        before now, recorded as if it had happened."""
        until = self.clock()
        simulators = [
            (c.id, c.config)
            for c in self.connectors.connectors
            if isinstance(c, SimulatorConnector)
        ]
        ids = {name for name, _ in simulators}
        log.info("making up the history", since=str(until - duration), simulators=sorted(ids))
        report = await backfill(
            simulators,
            others=[e for e in self.store.snapshot() if e.source not in ids],
            zones=self.zones.zones,
            positions=self.history_sink,
            records=self.records,
            policy=self.history.policy,
            widgets=self.widget_engine.registry,
            attributes=self._recorded_attributes,
            numbers_every=self._numbers_every,
            since=until - duration,
            until=until,
        )
        log.info("history made up", patches=report.patches, positions=report.positions)
        return report

    async def integration_call(
        self, integration: str, values: Mapping[str, JsonValue], entity: str | None, by: str
    ) -> IntegrationResult:
        """Call an integration for a feature of FloorMesh's, which checked its own rights."""
        if self.integration_service is None:
            raise RuntimeError("integrations need a database")
        return await self.integration_service.call(integration, values, entity=entity, by=by)

    async def _probe_attributes(self, entity: Entity, values: dict[str, JsonValue]) -> None:
        if self.actions is not None:
            await self.actions.apply(None, entity, values)

    def _numbers_every(self, entity: Entity) -> timedelta | None:
        return self.widget_engine.registry.match(entity).spec.numbers_every()

    def _person_name(self, person: str) -> str | None:
        """A person's name in the registry, by their id (`assigned`, ADR-0041)."""
        if self.people is None:
            return None
        try:
            found = self.people.known(uuid.UUID(person))
        except ValueError:
            return None
        return found.display_name if found is not None else None

    def _recorded_attributes(self, entity: Entity) -> frozenset[str] | None:
        """The attributes the history keeps of an entity: as its widget says."""
        return self.widget_engine.registry.match(entity).spec.recorded_attributes()

    async def _command(
        self, entity: Entity, name: str, args: dict[str, JsonValue], role: str | None = None
    ) -> tuple[CommandOutcome, str | None]:
        """A command to an entity's device, through its connector (ADR-0025); a station's
        goes to its device of the command's role."""
        if entity.source == STATION_SOURCE and entity.id in self.stations.stations:
            device = self.stations.device(entity.id, role)
            if device is None:
                raise ConflictError(f"{entity.id!r} has no device reporting to take it")
            entity = device
        try:
            return await self.connectors.command(entity, name, args)
        except CommandsUnsupportedError as error:
            raise ConflictError(f"{entity.id!r} takes no commands: {error}") from None

    def _kind_of(self, entity_id: str) -> str | None:
        entity = self.store.get(entity_id)
        return entity.kind if entity is not None else None

    async def reload_zones(self) -> None:
        """Give the zone engine the zones of every published map."""
        if self.maps is None:
            return
        zones = await self.maps.published_zones()
        # Walkways are where people walk (ADR-0028): crossing one is no zone event.
        self.zones.set_zones(z for z in zones if z.type != WALKWAY)
        self.places = PlaceTree(zones)
        log.info("zones loaded", zones=len(zones), places=len(self.places.places))

    def _producing_of(self, entity: Entity) -> Producing | None:
        """How an entity produces, as its widget's `oee` says (ADR-0055)."""
        package = self.widget_engine.registry.match(entity)
        oee = package.spec.oee
        if oee is None:
            return None
        totals = {total.id: total for total in package.spec.totals}
        pieces = totals.get(oee.pieces)
        scrap = totals.get(oee.scrap) if oee.scrap is not None else None
        return Producing(package.id, oee, pieces, scrap) if pieces is not None else None

    def schedule_of(self, entity_id: str) -> Schedule | None:
        """The calendar of the place an entity is in: its nearest place with one."""
        zones = self.zones.membership(entity_id)
        places = self.places.holding(zones)
        if not places:
            return self.shifts.schedule(())
        # Nearest first: the places it is in directly, deepest first, then those above.
        by_depth = sorted(places, key=lambda p: -len(self.places.ancestors(p)))
        return self.shifts.schedule(by_depth)

    def _system_alarm_rules(self) -> list[AlarmRuleSpec]:
        """FloorMesh's own alarm rules: a siren out of order, when alarms sound sirens."""
        policy = self.alarm_config.sirens
        return [fault_rule(policy)] if policy is not None else []

    def place_schedule(self, place: str) -> Schedule | None:
        """The calendar of a place: its own, or the nearest of the places above it."""
        return self.shifts.schedule([place, *self.places.ancestors(place)])

    def present_by_place(self) -> dict[str, int]:
        """How many people clocked in, by place (ADR-0025)."""
        return self.attendance.by_place(
            self.places,
            self.zones.membership,
            [e.id for e in self.store.snapshot() if e.kind in CLOCK_KINDS],
        )

    async def _alarms(self, engine: AlarmEngine, every: float = 1.0) -> None:
        """Alarm rules watched, and alarms escalated, every `every` s (ADR-0027)."""
        while True:
            await asyncio.sleep(every)
            try:
                with self.telemetry.timed("alarms"):
                    await engine.step(self.clock())
                    if self.escalator is not None:
                        await self.escalator.step(self.clock())
                    self.evacuation.step()
                    if self.sirens is not None:
                        await self.sirens.step(self.clock())
                    self._mark_alarms(engine)
            except Exception:
                log.exception("alarms not watched")

    def _mark_alarms(self, engine: AlarmEngine) -> None:
        """Entities know their open alarms (`Entity.alarm`), for widgets and views."""
        marks = entity_alarms(engine.open, self.clock())
        for entity_id in self._alarm_marks.keys() | marks.keys():
            if marks.get(entity_id) != self._alarm_marks.get(entity_id):
                self.ingestor.set_alarm(entity_id, marks.get(entity_id))
        self._alarm_marks = marks

    async def _notifications(self, dispatcher: Dispatcher, every: float = 1.0) -> None:
        """The outbox delivered (ADR-0027)."""
        while True:
            await asyncio.sleep(every)
            try:
                with self.telemetry.timed("notifications"):
                    await dispatcher.step()
            except Exception:
                log.exception("alarm notifications not delivered")

    async def _attendance(self, every: float = 0.5) -> None:
        """Time clocks' readings become attendance events (ADR-0025)."""
        while True:
            await asyncio.sleep(every)
            try:
                self.attendance.step()
            except Exception:
                log.exception("attendance not followed")

    async def _restore_attendance(self) -> None:
        """Who is in: the last day of clock-ins and clock-outs (or `max_presence`, if
        longer), from the history."""
        reader = self.history_reader
        if reader is None:
            return
        now = self.clock()
        back = max(timedelta(days=1), self.attendance.max_presence)
        types = [
            "attendance.clock_in",
            "attendance.clock_out",
            "attendance.rejected",
            "attendance.cleared",
        ]
        try:
            rows = await reader.events_between(now - back, now, types)
        except Exception:
            log.exception("attendance: the history could not be read")
            return
        events = []
        for row in rows:
            event = EVENT_TYPES[row.type].model_validate(row.data)
            if isinstance(event, AttendanceEvent):
                events.append(event)
        self.attendance.restore(events)
        log.info("attendance restored", present=len(self.attendance.present))

    async def _metrics(self, every: float = 2.0) -> None:
        """Derived metrics (ADR-0026): read what changes, work them out every `every` s."""
        changes = self.bus.subscribe(EntityUpdated, EntityRemoved, name="metrics")
        try:
            await self._warm_metrics()
        except Exception:
            log.exception("metrics: the history could not be read")
        while True:
            for event in changes.drain():
                if isinstance(event, EntityRemoved):
                    self.metrics.forget(event.entity.id)
                elif isinstance(event, EntityUpdated) and event.changed not in DERIVED:
                    self.metrics.observe(event.entity, event.ts)
            with self.telemetry.timed("metrics"):
                self.metrics.tick(self.clock())
            await asyncio.sleep(every)

    async def _totals(
        self, every: float = 10.0, write_every: float = 60.0, read_every: float = 1.0
    ) -> None:
        """Hourly totals (ADR-0048): read what changes every `read_every` s (every entity's
        changes come, and a busy site fills a subscriber's queue in a few seconds), check
        every `every` s for entities reported without a change, write every `write_every` s
        and when an hour ends."""
        changes = self.bus.subscribe(EntityUpdated, EntityRemoved, name="totals")
        try:
            readings = await self.totals.sink.last_readings(self.clock() - MAX_SPREAD)
            self.totals.restore(readings)
            self.oee.restore(readings)
            if closed := await self.stops.close_open(self.clock()):
                log.info("stops ended by the start", stops=closed)
        except Exception:
            log.exception("totals: the last readings could not be read")
        checked: datetime | None = None
        written = self.clock()
        while True:
            for event in changes.drain():
                if isinstance(event, EntityRemoved):
                    self.oee.forget(event.entity.id, event.ts)
                elif isinstance(event, EntityUpdated) and event.changed not in DERIVED:
                    self.totals.observe(event.entity, event.ts)
                    self.oee.observe(event.entity, event.ts)
            now = self.clock()
            if checked is None or (now - checked).total_seconds() >= every:
                self.totals.tick(now)
                self.oee.tick(now)
                checked = now
            if (now - written).total_seconds() >= write_every or hour_of(now) != hour_of(written):
                try:
                    await finish(self.totals.flush())
                    await finish(self._flush_oee())
                except Exception:
                    log.exception("totals could not be written, will retry")
                written = now
            await asyncio.sleep(read_every)

    async def _flush_oee(self) -> int:
        """Write the time given to states since the last time, and what happened to stops
        (ADR-0055); on failure they wait again."""
        notes = self.oee.take_notes()
        try:
            await self.stops.apply(notes)
        except BaseException:
            self.oee.give_notes_back(notes)
            raise
        rows = self.oee.take()
        if not rows:
            return 0
        try:
            await self.totals.sink.add(rows)
        except BaseException:
            self.oee.give_back(rows)
            raise
        return len(rows)

    async def _warm_metrics(self) -> None:
        """Read the last window of the history, so that metrics are right from the start."""
        window = self.metrics.longest_window
        reader = self.history_reader
        if reader is None or window <= timedelta(0):
            return
        now = self.clock()
        since = now - window
        kinds = self.metrics.kinds
        if kinds is not None and not kinds:
            return
        states: dict[str, tuple[str, dict[str, Any] | None]] = {}
        past: list[tuple[Entity, datetime]] = []
        for rows in (await reader.states_at(since), await reader.states_between(since, now)):
            for row in rows:
                if kinds is not None and row.kind not in kinds:
                    continue  # no metrics to read back
                before = states.get(row.entity_id)
                state = rebuild(before[1] if before else None, row)
                states[row.entity_id] = (row.kind, state)
                if state is not None:
                    past.append((past_entity(row.entity_id, row.kind, state), max(row.ts, since)))
        past.sort(key=lambda p: p[1])
        self.metrics.warm(past)
        log.info("metrics warmed", entities=len({e.id for e, _ in past}), since=since.isoformat())

    def _load_counters(self) -> LoadCounters:
        inbound = [h for h in self.connectors.health() if h.direction == "inbound"]
        return LoadCounters(
            messages=sum(h.messages_total for h in inbound),
            view_updates=self.live.view_updates,
            looks=self.widget_engine.looks_resolved,
            session_updates=self.live.updates_sent,
            coalesced=sum(h.coalesced_total for h in inbound),
            sessions=len(self.live.sessions),
        )

    def _measure_capacity(self) -> CapacityReport | None:
        outbound = sum(1 for h in self.connectors.health() if h.direction == "outbound")
        try:
            return calibrate(
                self.zones.zones,
                self.widget_engine,
                self.bus.subscriber_count + outbound,
                self.clock(),
                compression=self.settings.ws_compression,
            )
        except Exception:  # a measure that fails never stops the server
            log.exception("the capacity could not be measured")
            return None

    async def _confirm_zones(self, every: float = 1.0) -> None:
        """Entries into zones with a `min_dwell`, for entities that stopped reporting."""
        while True:
            self.ingestor.confirm_zones()
            await asyncio.sleep(every)

    @staticmethod
    async def _prune_outbox(outbox: ConnectorOutbox, every: float = 3600.0) -> None:
        """Forget the deliveries of outbound connectors kept long enough (ADR-0042)."""
        while True:
            try:
                if pruned := await outbox.prune():
                    log.info("connector deliveries forgotten", deliveries=pruned)
            except Exception:  # the database away for a while: next time
                log.exception("connector deliveries not pruned")
            await asyncio.sleep(every)

    @staticmethod
    async def _keep_days(totals: PostgresTotals) -> None:
        """The hourly totals' days in the site's time, made unless they are (ADR-0056):
        until then, reports add the hours up."""
        try:
            await totals.keep_days()
        except Exception:  # the database away: next start
            log.exception("the daily totals could not be made")

    async def _prune_stops(self, every: float = 3600.0) -> None:
        """Forget the stops as old as the hourly totals that hold their time (ADR-0055)."""
        while True:
            try:
                before = self.clock() - self.settings.history_totals_retention
                if pruned := await self.stops.prune(before):
                    log.info("stops forgotten", stops=pruned)
            except Exception:  # the database away for a while: next time
                log.exception("stops not pruned")
            await asyncio.sleep(every)

    @staticmethod
    async def _purge_sessions(auth: AuthService, every: float = 3600.0) -> None:
        while True:
            await finish(auth.sessions.purge_expired())
            await asyncio.sleep(every)

    async def stop(self) -> None:
        self.started = False
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []
        if self.agent is not None:
            await self.agent.stop()  # its turns end while the database answers
        await self.live.stop()
        await self.connectors.stop()
        if self.location_states is not None:
            await self.location_states.flush()  # what the connectors said last
        await self.widget_engine.stop()
        # What the recorders still hold (their tasks may have been stopped before they ran).
        await self.history.flush()
        self.states.collect()
        await self.states.flush()
        self.events.drain()
        await self.events.flush()
        try:
            await self.totals.flush()
            self.oee.tick(self.clock())
            await self._flush_oee()
        except Exception:
            log.exception("totals could not be written at shutdown")
        if self.maps is not None:
            await self.maps.close()
        await self.assets.close()
        await self.integration_caller.close()
        if self.identity_http is not None:
            await self.identity_http.aclose()
        if self.engine is not None:
            await self.engine.dispose()

    @staticmethod
    async def _check_schema(engine: AsyncEngine) -> None:
        current, head = await current_revision(engine), head_revision()
        if current != head:
            raise SchemaOutOfDateError(
                f"database schema is at {current or 'base'}, expected {head}: "
                "run `floormesh db upgrade`"
            )


def _demo_sites(root: Path) -> list[tuple[Path, str]]:
    """The demo's other maps: the directories under it with a site manifest."""
    return [
        (site.parent, load_site_directory(site.parent)[0].title or site.parent.name)
        for site in sorted(root.glob("*/site.yaml"))
    ]


def _demo_integrations(folder: Path) -> list[Integration]:
    if not folder.is_dir():
        return []
    return [
        Integration.model_validate(load_yaml(path.read_text(encoding="utf-8")))
        for path in sorted(folder.glob("*.yaml"))
    ]


def _demo_rules(folder: Path) -> list[AlarmRuleSpec]:
    if not folder.is_dir():
        return []
    return [
        AlarmRuleSpec.model_validate(load_yaml(path.read_text(encoding="utf-8")))
        for path in sorted(folder.glob("*.yaml"))
    ]
