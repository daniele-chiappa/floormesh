# 0003. Contract generation from the backend models

- **Status:** accepted
- **Date:** 2026-09-26

## Context

The Pydantic models are the source of truth for every shape that crosses a
process boundary: entities, floor scenes, API responses and, later, WebSocket
messages. The web client needs matching TypeScript types, and alternative
clients (see [ADR-0001](0001-renderer-agnostic-scene.md)) need a
language-neutral description. Hand-written copies drift silently.

## Decision

- **One JSON Schema bundle.** `python -m floormesh.contracts` renders every
  model listed in `CONTRACT_MODELS` into `contracts/floormesh.schema.json`
  (JSON Schema 2020-12). Every referenced model is a named entry in `$defs`;
  the root is an `anyOf` over the top-level contracts. Clients reference
  definitions as `floormesh.schema.json#/$defs/Entity`.
- **Serialization mode.** The bundle describes what the backend *emits*.
  Contract models derive from `ContractModel`, which rejects unknown fields,
  NaN and infinity, is frozen, and marks defaulted fields as required in the
  serialization schema. Clients therefore never see optional fields for values
  the backend always sends. Field docstrings become schema descriptions, and
  per-field titles are omitted.
- **Named shared types.** Reused shapes such as `Vec2`, `Ring` and `Primitive`
  are declared as PEP 695 `type` aliases, which Pydantic exports as named
  definitions instead of inlining them.
- **TypeScript from the bundle.** `frontend/scripts/generate-contracts.ts` uses
  `json-schema-to-typescript` to write `frontend/src/generated/contracts.ts`.
  The tool predates 2020-12, so a small preprocessing step rewrites
  `prefixItems` tuples into the draft-07 form and drops `default` keywords,
  which would otherwise make it duplicate referenced types.
- **Generated files are committed** and checked for drift by a test on each
  side: pytest compares the bundle with the models, and Vitest compares the
  TypeScript with the bundle. Each CI job catches stale contracts with its own
  toolchain. `scripts/generate-contracts.sh` regenerates both.

## Alternatives considered

- **One schema file per model.** Shared definitions get duplicated in each file,
  and generating TypeScript from several files produces clashing names.
- **TypeScript from FastAPI's OpenAPI document.** It only covers REST
  endpoints: WebSocket messages and `scene.json` files would stay untyped, and
  the contracts would be tied to HTTP.
- **Python-to-TypeScript converters.** The available ones are thin wrappers
  around the same JSON Schema step, or unmaintained.
- **Hand-written TypeScript.** Drifts from the backend.

## Consequences

- Contract changes show up in review as diffs of the bundle and of the
  generated types (marked `linguist-generated`).
- Inbound payloads are validated by the same models, where defaults do apply.
  A validation-mode bundle can be published when external producers need one,
  for example for an HTTP ingest API. Until then, inbound-only models such as
  `EntityPatch` are a Python plugin interface, not a published contract.
- Quirks of the TypeScript generator are isolated in one function and covered
  by the drift test.
