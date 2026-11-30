import json
from pathlib import Path
from typing import Any

from floormesh.api import graphql
from floormesh.contracts import (
    CONTRACT_INPUTS,
    CONTRACT_MODELS,
    build_connector_fields,
    build_documents_schema,
    build_schema,
    config_field_names,
    main,
    render_connector_fields,
    render_documents_schema,
    render_phrases,
    render_presets,
    render_schema,
)

BUNDLE = Path(__file__).resolve().parents[2] / "contracts" / "floormesh.schema.json"
SDL = Path(__file__).resolve().parents[2] / "contracts" / "floormesh.graphql"
DOCUMENTS = Path(__file__).resolve().parents[2] / "contracts" / "documents.schema.json"
PRESETS = Path(__file__).resolve().parents[2] / "contracts" / "presets.json"
PHRASES = Path(__file__).resolve().parents[2] / "contracts" / "phrases.json"
CONNECTOR_FIELDS = Path(__file__).resolve().parents[2] / "contracts" / "connector-fields.json"


def test_committed_bundle_is_up_to_date() -> None:
    assert BUNDLE.read_text(encoding="utf-8") == render_schema(), (
        "contracts/floormesh.schema.json is stale: run scripts/generate-contracts.sh"
    )


def test_every_reference_resolves() -> None:
    schema = build_schema()
    refs: list[str] = []

    def collect(node: Any) -> None:
        if isinstance(node, dict):
            if isinstance(ref := node.get("$ref"), str):
                refs.append(ref)
            for value in node.values():
                collect(value)
        elif isinstance(node, list):
            for value in node:
                collect(value)

    collect(schema)

    assert refs
    assert {ref.removeprefix("#/$defs/") for ref in refs} <= set(schema["$defs"])


def test_top_level_contracts_are_exported() -> None:
    top_level = {entry["$ref"] for entry in build_schema()["anyOf"]}

    models = (*CONTRACT_MODELS, *CONTRACT_INPUTS)
    assert top_level == {f"#/$defs/{model.__name__}" for model in models}


def test_request_bodies_keep_defaulted_fields_optional() -> None:
    user_create = build_schema()["$defs"]["UserCreate"]

    assert user_create["required"] == ["username"]


def test_serialization_schema_marks_defaulted_fields_required() -> None:
    position = build_schema()["$defs"]["Position"]

    assert {"z", "theta", "ts_received"} <= set(position["required"])
    assert position["additionalProperties"] is False


def test_cli_writes_and_checks(tmp_path: Path) -> None:
    output = tmp_path / "bundle.schema.json"

    assert main([str(output), "--check"]) == 1
    assert main([str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8")) == build_schema()
    assert main([str(output), "--check"]) == 0


def test_committed_graphql_schema_is_up_to_date(tmp_path: Path) -> None:
    assert SDL.read_text(encoding="utf-8") == graphql.render_sdl(), (
        "contracts/floormesh.graphql is stale: run scripts/generate-contracts.sh"
    )
    stale = tmp_path / "old.graphql"
    stale.write_text("type Query { old: Int }\n")
    assert graphql.main([str(SDL), "--check"]) == 0
    assert graphql.main([str(stale), "--check"]) == 1


def test_committed_documents_bundle_is_up_to_date() -> None:
    assert DOCUMENTS.read_text(encoding="utf-8") == render_documents_schema(), (
        "contracts/documents.schema.json is stale: run scripts/generate-contracts.sh"
    )


def test_committed_presets_are_up_to_date() -> None:
    assert PRESETS.read_text(encoding="utf-8") == render_presets(), (
        "contracts/presets.json is stale: run scripts/generate-contracts.sh"
    )


def test_committed_phrases_are_up_to_date() -> None:
    assert PHRASES.exists()
    assert PHRASES.read_text(encoding="utf-8") == render_phrases(), (
        "contracts/phrases.json is stale: run scripts/generate-contracts.sh"
    )


def test_committed_connector_fields_are_up_to_date() -> None:
    assert CONNECTOR_FIELDS.exists()
    assert CONNECTOR_FIELDS.read_text(encoding="utf-8") == render_connector_fields(), (
        "contracts/connector-fields.json is stale: run scripts/generate-contracts.sh"
    )


def test_connector_fields_name_every_type_shipped_and_its_nested_fields() -> None:
    book = build_connector_fields()
    types = book["types"]

    assert {"mqtt-generic", "mqtt-generic-out", "webhook-in", "opcua", "simulator"} <= set(types)
    assert types["mqtt-generic"]["direction"] == "inbound"
    assert types["webhook-out"]["direction"] == "outbound"
    # The broker's (a $ref), a subscription's (an array's items), a mapping's (an anyOf
    # with null), a source's (a map's values).
    assert {"broker", "client_id", "subscriptions", "topic", "mapping", "x", "template"} <= set(
        types["mqtt-generic"]["fields"]
    )
    assert "rotation" in types["vda5050"]["fields"]  # only in `maps`' values
    assert book["fields"] == sorted({name for entry in types.values() for name in entry["fields"]})
    for entry in types.values():
        assert entry["fields"] == sorted(entry["fields"])


def test_config_field_names_follow_refs_once() -> None:
    schema = {
        "$defs": {
            "Node": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "children": {"$ref": "#/$defs/Nodes"}},
            },
            "Nodes": {"type": "array", "items": {"$ref": "#/$defs/Node"}},
        },
        "type": "object",
        "properties": {
            "root": {"anyOf": [{"$ref": "#/$defs/Node"}, {"type": "null"}], "default": None},
            "tags": {"type": "object", "additionalProperties": {"type": "string"}},
            "fixed": {"type": "object", "default": {"not_a_field": 1}},
        },
    }

    assert config_field_names(schema) == ["children", "fixed", "name", "root", "tags"]


def test_documents_are_in_validation_mode() -> None:
    """Fields with defaults are optional, as people write them."""
    view = build_documents_schema()["$defs"]["ViewSpec"]
    assert set(view["required"]) == {"id", "title", "maps"}
    assert "SiteManifest" in build_documents_schema()["$defs"]
