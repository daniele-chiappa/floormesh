"""Export the shared contracts as one JSON Schema bundle (ADR-0003).

The Pydantic models are the source of truth. This module renders them, in
serialization mode (what the backend emits), into `contracts/floormesh.schema.json`;
the frontend generates its TypeScript types from that file.

Usage::

    python -m floormesh.contracts ../contracts/floormesh.schema.json          # write
    python -m floormesh.contracts ../contracts/floormesh.schema.json --check  # verify
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from pydantic.json_schema import GenerateJsonSchema, models_json_schema
from pydantic_core import CoreSchema

from floormesh.aas.models import EntityShell, ShellSummary
from floormesh.agent.protocol import (
    AgentFromBackend,
    AgentFromEditor,
    AgentFromService,
    AgentFromView,
    AgentStatus,
    AgentToEditor,
    AgentToView,
)
from floormesh.alarms.evacuation import Evacuation
from floormesh.alarms.lifecycle import (
    Acknowledge,
    AlarmDetail,
    AlarmRuleCheck,
    Assign,
    Comment,
    Shelve,
    Unshelve,
    ViewAlarms,
)
from floormesh.alarms.models import AlarmOccurrence, AlarmRuleInfo, AlarmRuleSpec
from floormesh.api.connectors import ConnectorCheck
from floormesh.api.evacuation import EvacuationCall
from floormesh.api.health import HealthResponse, ReadyResponse
from floormesh.api.help import HelpGuide, HelpGuides, HelpPage
from floormesh.api.system import SystemInfo
from floormesh.auth.models import (
    ApiTokenCreate,
    ApiTokenCreated,
    ApiTokenInfo,
    AuthConfig,
    CurrentUser,
    IdentitySourceInfo,
    LoginRequest,
    PasswordChange,
    PasswordReset,
    SessionInfo,
    TeamCreate,
    TeamInfo,
    TeamUpdate,
    TokenSessionInfo,
    UserCreate,
    UserInfo,
    UserUpdate,
)
from floormesh.connectors.health import ConnectorHealth, ConnectorLogEntry
from floormesh.connectors.manager import ConnectorInstance
from floormesh.connectors.opcua.browse import OpcUaBrowse
from floormesh.connectors.opcua.certificates import CertificateInfo
from floormesh.connectors.outbox import ConnectorDeliveries
from floormesh.connectors.probe import ConnectorProbe
from floormesh.connectors.registry import ConnectorRegistry, ConnectorTypeInfo
from floormesh.connectors.service import MappingTrial, MappingTrialRequest, OpcUaBrowseRequest
from floormesh.connectors.store import ConnectorInstanceInfo
from floormesh.connectors.webhook_in import PushResult
from floormesh.core.entity import Entity
from floormesh.core.locations import Location, LocationList
from floormesh.editing.presets import all_presets
from floormesh.energy.baselines import BaselineInfo, BaselineReport
from floormesh.energy.report import EnergyReport
from floormesh.integrations.models import (
    Integration,
    IntegrationCall,
    IntegrationCallRequest,
    IntegrationInfo,
    IntegrationResult,
    IntegrationTrial,
)
from floormesh.live.actions import ActionOutcome, ActionRun
from floormesh.live.analysis import Analysis
from floormesh.live.cables import (
    CableInfo,
    CableList,
    CableReport,
    FollowWalls,
    LinkChange,
    LinkRoute,
    RoutePreview,
    WaypointList,
)
from floormesh.live.embed import EmbedFromHost, EmbedFromView
from floormesh.live.heatmap import Heatmap
from floormesh.live.messages import MessageJournal, MessagePost
from floormesh.live.moves import EntityChange, EntityCreate, EntityMove, EntityRack, PlacedEntity
from floormesh.live.places import ViewPlaces
from floormesh.live.protocol import WsMessage, WsSubscribe
from floormesh.live.replay import ReplayChunk, ReplayEvents
from floormesh.live.search import SearchResults
from floormesh.mapping.analysis import DrawingAnalysis, DrawingEstimate
from floormesh.mapping.buildings import RoomsRequest, RoomsResult
from floormesh.mapping.checks import DraftCheck
from floormesh.mapping.fill import FillRequest, FillResult
from floormesh.mapping.journeys import Journey
from floormesh.mapping.manifest import SiteManifest
from floormesh.mapping.phrases import PHRASES
from floormesh.mapping.racks import RackStructure
from floormesh.mapping.rules import GeneratorInfo, RuleTest, RuleTestResult
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.sketch import SketchDocument
from floormesh.mapping.unions import UnionRequest, UnionResult
from floormesh.oee.report import OeeReport
from floormesh.oee.service import ReasonGiven, StopInfo, StopJournal
from floormesh.people.assignments import (
    AssignablePeople,
    Assignment,
    AssignmentList,
    AssignmentRevision,
    AssignmentWrite,
    ViewShifts,
)
from floormesh.people.models import PeopleImport, PeoplePage, Person, PersonWrite
from floormesh.views.models import (
    BuildReport,
    DraftInfo,
    FloorEdit,
    FloorEdited,
    FloorPreview,
    FloorsChanged,
    FloorsEdit,
    MapCreate,
    MapInfo,
    MapUpdate,
    MapViews,
    Rollback,
    ShareCreate,
    ShareCreated,
    SharedView,
    ShareLinkInfo,
    ShareOpen,
    TakenIds,
    ViewCheck,
    ViewInfo,
    ViewSpec,
    ViewTeams,
)
from floormesh.views.navigation import NavigationInfo, Route, RouteTestResult
from floormesh.views.widgets import (
    WidgetCatalog,
    WidgetCreate,
    WidgetDraft,
    WidgetEntry,
    WidgetPreview,
    WidgetPreviewRequest,
    WidgetRollback,
    WidgetUsage,
    WidgetVersionInfo,
)
from floormesh.widgets.cards import CardContent
from floormesh.widgets.models import ResolvedWidget, WidgetInfo, WidgetSpec
from floormesh.widgets.procedural import MeshGeneratorInfo

CONTRACT_MODELS: tuple[type[BaseModel], ...] = (
    ReplayChunk,
    ReplayEvents,
    Heatmap,
    Analysis,
    ViewPlaces,
    EnergyReport,
    BaselineInfo,
    BaselineReport,
    ShellSummary,
    EntityShell,
    SearchResults,
    ViewAlarms,
    NavigationInfo,
    Route,
    RouteTestResult,
    Journey,
    Evacuation,
    AlarmOccurrence,
    AlarmDetail,
    AlarmRuleInfo,
    AlarmRuleCheck,
    Entity,
    FloorScene,
    RackStructure,
    Location,
    LocationList,
    SketchDocument,
    HealthResponse,
    ReadyResponse,
    HelpGuide,
    HelpGuides,
    HelpPage,
    ConnectorHealth,
    ConnectorTypeInfo,
    ConnectorInstance,
    ConnectorInstanceInfo,
    ConnectorCheck,
    ConnectorProbe,
    CertificateInfo,
    OpcUaBrowseRequest,
    OpcUaBrowse,
    ConnectorLogEntry,
    ConnectorDeliveries,
    PushResult,
    MappingTrialRequest,
    MappingTrial,
    Integration,
    IntegrationInfo,
    IntegrationCallRequest,
    IntegrationTrial,
    IntegrationResult,
    IntegrationCall,
    PersonWrite,
    Person,
    PeoplePage,
    PeopleImport,
    AssignmentWrite,
    Assignment,
    AssignmentList,
    AssignmentRevision,
    AssignablePeople,
    ViewShifts,
    SystemInfo,
    AuthConfig,
    CurrentUser,
    SessionInfo,
    TokenSessionInfo,
    IdentitySourceInfo,
    UserInfo,
    TeamInfo,
    ApiTokenInfo,
    ApiTokenCreate,
    ApiTokenCreated,
    MapInfo,
    DraftInfo,
    FloorEdited,
    FloorsChanged,
    MapViews,
    TakenIds,
    BuildReport,
    FloorPreview,
    DrawingAnalysis,
    DrawingEstimate,
    FillRequest,
    FillResult,
    RoomsRequest,
    RoomsResult,
    UnionRequest,
    UnionResult,
    DraftCheck,
    EntityMove,
    EntityRack,
    MessageJournal,
    StopJournal,
    OeeReport,
    StopInfo,
    ReasonGiven,
    ActionRun,
    ActionOutcome,
    EntityCreate,
    EntityChange,
    PlacedEntity,
    GeneratorInfo,
    RuleTest,
    RuleTestResult,
    ViewInfo,
    ViewCheck,
    ViewTeams,
    ShareLinkInfo,
    ShareCreated,
    SharedView,
    WidgetInfo,
    ResolvedWidget,
    MeshGeneratorInfo,
    WidgetCatalog,
    WidgetEntry,
    WidgetDraft,
    WidgetVersionInfo,
    WidgetUsage,
    WidgetPreview,
    CableList,
    CableInfo,
    CableReport,
    LinkRoute,
    WaypointList,
    WsMessage,
    EmbedFromHost,
    EmbedFromView,
    AgentToEditor,
    AgentToView,
    AgentFromBackend,
    AgentStatus,
)
"""Top-level contracts emitted by the backend. Every model they reference is exported too."""

CONTRACT_INPUTS: tuple[type[BaseModel], ...] = (
    CardContent,
    MessagePost,
    LoginRequest,
    PasswordChange,
    PasswordReset,
    UserCreate,
    UserUpdate,
    TeamCreate,
    TeamUpdate,
    MapCreate,
    MapUpdate,
    FloorEdit,
    FloorsEdit,
    Rollback,
    ShareCreate,
    ShareOpen,
    WidgetCreate,
    WidgetRollback,
    WidgetPreviewRequest,
    LinkChange,
    RoutePreview,
    FollowWalls,
    WsSubscribe,
    AgentFromEditor,
    AgentFromView,
    AgentFromService,
    Acknowledge,
    Shelve,
    Unshelve,
    Assign,
    Comment,
    EvacuationCall,
)
"""Request bodies, exported in validation mode: fields with defaults are optional."""

JSON_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"

DOCUMENT_MODELS: tuple[type[BaseModel], ...] = (
    ViewSpec,
    SiteManifest,
    SketchDocument,
    WidgetSpec,
    AlarmRuleSpec,
)
"""Documents people write (view definitions, site manifests, widget definitions, alarm rules), in
validation mode: editors validate against them before the server checks what a schema
cannot (maps, floors, access, files)."""


class _ContractJsonSchema(GenerateJsonSchema):
    """Pydantic's generator without per-field titles.

    Field titles ("Ts Source") add noise to the published schema, and code
    generators turn every titled sub-schema into a named type alias.
    """

    def field_title_should_be_set(self, schema: CoreSchema) -> bool:
        return False


def build_schema() -> dict[str, Any]:
    _, bundle = models_json_schema(
        [(model, "serialization") for model in CONTRACT_MODELS]
        + [(model, "validation") for model in CONTRACT_INPUTS],
        ref_template="#/$defs/{model}",
        schema_generator=_ContractJsonSchema,
    )
    return {
        "$schema": JSON_SCHEMA_DIALECT,
        "title": "FloorMeshContracts",
        "description": (
            "Shared FloorMesh contracts. Generated from the backend models by "
            "`python -m floormesh.contracts`; do not edit by hand."
        ),
        "anyOf": [
            {"$ref": f"#/$defs/{model.__name__}"} for model in (*CONTRACT_MODELS, *CONTRACT_INPUTS)
        ],
        "$defs": bundle["$defs"],
    }


def render_schema() -> str:
    return json.dumps(build_schema(), indent=2, ensure_ascii=False) + "\n"


def build_documents_schema() -> dict[str, Any]:
    _, bundle = models_json_schema(
        [(model, "validation") for model in DOCUMENT_MODELS],
        ref_template="#/$defs/{model}",
        schema_generator=_ContractJsonSchema,
    )
    return {
        "$schema": JSON_SCHEMA_DIALECT,
        "title": "FloorMeshDocuments",
        "description": (
            "Documents written by people (view definitions, site manifests, widget definitions), "
            "as the backend "
            "accepts them. Generated by `python -m floormesh.contracts`; do not edit by hand."
        ),
        "anyOf": [{"$ref": f"#/$defs/{model.__name__}"} for model in DOCUMENT_MODELS],
        "$defs": bundle["$defs"],
    }


def render_documents_schema() -> str:
    return json.dumps(build_documents_schema(), indent=2, ensure_ascii=False) + "\n"


def render_presets() -> str:
    """`contracts/presets.json`: what shapes are drawn as, for the editor (the server's are
    `floormesh.editing.presets`)."""
    return json.dumps(all_presets().model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"


def render_phrases() -> str:
    """`contracts/phrases.json`: the English of the phrases a draft's checks and builds
    give (`Issue.phrase`, `FloorBuildInfo.warning_phrases`) and the decimals of their
    numbers, for clients to write them in the person's language (ADR-0074)."""
    data = {
        "english": dict(sorted(PHRASES.english.items())),
        "digits": dict(sorted(PHRASES.digits().items())),
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def config_field_names(schema: dict[str, Any]) -> list[str]:
    """The names of every field of a config's JSON Schema, nested ones too: through its
    `$ref`s, `anyOf`s (a field that may be `null`), arrays' items and maps' values."""
    defs: dict[str, Any] = schema.get("$defs", {})
    names: set[str] = set()
    followed: set[str] = set()

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        ref = node.get("$ref")
        if isinstance(ref, str) and ref not in followed:
            followed.add(ref)
            walk(defs[ref.removeprefix("#/$defs/")])
        for name, field in node.get("properties", {}).items():
            names.add(name)
            walk(field)
        for key in ("anyOf", "oneOf", "allOf", "prefixItems"):
            for option in node.get(key, ()):
                walk(option)
        for key in ("items", "additionalProperties"):
            walk(node.get(key))
        for value in node.get("patternProperties", {}).values():
            walk(value)

    walk(schema)
    return sorted(names)


def build_connector_fields() -> dict[str, Any]:
    registry = ConnectorRegistry.discover()
    if registry.broken:
        raise RuntimeError(f"connector types failed to load: {registry.broken}")
    types = {
        info.type: {"direction": info.direction, "fields": config_field_names(info.config_schema)}
        for info in registry.describe()
        if registry.get(info.type).__module__.startswith("floormesh.")
    }
    return {
        "types": types,
        "fields": sorted({name for entry in types.values() for name in entry["fields"]}),
    }


def render_connector_fields() -> str:
    """`contracts/connector-fields.json`: each connector type FloorMesh ships, its direction
    and the names of its config's fields, and all those names, for clients to name the
    fields of a connector's form in the person's language (ADR-0074)."""
    return json.dumps(build_connector_fields(), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m floormesh.contracts", description=__doc__)
    parser.add_argument("output", type=Path, help="path of the JSON Schema bundle")
    parser.add_argument(
        "--check", action="store_true", help="fail if the file differs instead of writing it"
    )
    parser.add_argument(
        "--documents", type=Path, help="also the documents bundle (view definitions, manifests)"
    )
    parser.add_argument("--presets", type=Path, help="also what shapes are drawn as")
    parser.add_argument("--phrases", type=Path, help="also the phrases of checks and builds")
    parser.add_argument(
        "--connector-fields", type=Path, help="also the fields of each connector type's config"
    )
    args = parser.parse_args(argv)

    outputs: list[tuple[Path, str]] = [(args.output, render_schema())]
    if args.documents is not None:
        outputs.append((args.documents, render_documents_schema()))
    if args.presets is not None:
        outputs.append((args.presets, render_presets()))
    if args.phrases is not None:
        outputs.append((args.phrases, render_phrases()))
    if args.connector_fields is not None:
        outputs.append((args.connector_fields, render_connector_fields()))
    if args.check:
        stale = [
            p for p, text in outputs if not p.exists() or p.read_text(encoding="utf-8") != text
        ]
        for path in stale:
            print(f"{path} is out of date: run scripts/generate-contracts.sh", file=sys.stderr)
        return 1 if stale else 0
    for path, text in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
