# 0015. Documents people write: a published validation schema, then the server

- **Status:** accepted
- **Date:** 2026-09-26

## Context

Editors write view definitions and site manifests, as forms or as YAML. They
should see mistakes as they type (spec §16: "editor YAML con validazione JSON
Schema"), and never be told "valid" for a document the server will refuse. The
contract bundle (ADR-0003) describes what the backend **emits**: there,
fields with defaults are required, so it rejects documents people legitimately
write without them. Some rules cannot be written in a schema at all: which
maps the editor can read, which floors those maps publish, who may confirm
that a public view shows people.

## Decision

- **A second bundle, in validation mode.** `contracts/documents.schema.json`
  holds `ViewSpec` and `SiteManifest` as the backend accepts them (defaults
  optional, unknown fields refused). It is generated with the other contracts
  and drift-tested.
- **The browser validates with Ajv** (JSON Schema 2020-12, all errors, no
  format checks) and reports problems by path. YAML is read with the YAML 1.2
  core schema (js-yaml), as the backend reads it: `on:` stays a key, and dates
  stay strings.
- **The server has the last word.** `POST /api/views/check` runs the same
  checks as saving (readable maps, existing floors, public privacy) without
  saving. The editor calls it shortly after each change, once the schema
  finds nothing. Saving checks everything again.
- **Optimistic locking in the UI.** The editor saves with `If-Match` and the
  revision it loaded. A concurrent change is reported rather than overwritten.

## Alternatives considered

- **Validating against the contract bundle.** It rejects valid documents
  whose defaulted fields are missing.
- **Adding the input models to the contract bundle.** Pydantic would rename
  the shared definitions (`ViewSpec-Input`, `ViewSpec-Output`) and break the
  generated TypeScript types.
- **Server-only validation.** It is correct, but slow to report typos and it
  needs the network for every keystroke; the schema catches most mistakes
  instantly.

## Consequences

- A manifest's semantic problems (unreadable files, clashing floor or zone
  ids) still appear only when building or publishing, as build warnings and
  errors.
- Ajv and js-yaml ship only with the editor pages, which are loaded on demand.
