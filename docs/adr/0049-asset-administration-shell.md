# 0049. The Asset Administration Shell in and out: shells beside entities, a read-only AAS server per view

- **Status:** accepted; JSON parts preferred superseded by [0052](0052-an-aasx-read-from-every-part-it-names.md)
- **Date:** 2026-10-07

## Context

The Asset Administration Shell (AAS, IEC 63278) is Industrie 4.0's digital twin:
for each asset, a shell with submodels (a digital nameplate, technical data,
documents, operational data), in a metamodel (IDTA-01001), an HTTP API (IDTA-01002)
and a package format, AASX (IDTA-01005). Machine makers deliver AASX packages with
their machines; plants keep shells in AAS repositories; other Industrie 4.0 systems
read them. Incentives for Industrie 4.0 machines in Italy ask for them to be
interconnected and documented.

FloorMesh draws the plant's assets as entities. Their makers' data (what a machine
is, its rated power, its manuals) lives in their shells, and what FloorMesh knows of
them now (status, metrics, energy) is what other systems would read from a shell.

An entity belongs to the source that reports it (ADR-0005): patches from another
source are refused, so a shell cannot write into an entity's attributes.

## Decision

**In: shells beside entities.**

- A shell belongs to an entity when its asset's global id
  (`assetInformation.globalAssetId`) is the entity's `asset_id` attribute. A shell is
  shown with its entity, never merged into its attributes.
- Shells come from **AASX packages** uploaded by administrators, and from **AAS
  repositories** (API v3) read by the `aas` connector: every `every` it lists the
  repository's shells and reads their submodels, with the connectors' rules for
  secrets (a reference) and their health. Both are kept in the database (the shell
  and its submodels as AAS JSON, where they came from); a package's supplementary
  files (manuals, pictures) go to the asset storage.
- An AASX is a zip read with limits: its size, the number of its parts, their size
  unpacked and their compression ratio; no part outside the package. XML parts are
  first parsed without DTDs or entities (`defusedxml`), JSON parts preferred.
- The library is Eclipse BaSyx's Python SDK (MIT): the metamodel, JSON, XML and AASX.
- An entity's window gets an **Asset** tab: the shell's digital nameplate and
  technical data as they are named in IDTA's submodel templates (02006, 02003), the
  documents of its handover documentation (02004), any other submodel as a tree.
  Files are served by the server, as attachments but for images and PDFs.

**Out: FloorMesh as a read-only AAS server, per view.**

- `/api/views/{view}/aas/v3/` is a base URL of the AAS API v3 for the entities the
  view shows whose widget exports them (`aas: {export: true}`): `GET /shells`,
  `/shells/{id}`, `/shells/{id}/submodel-refs`, `/submodels`, `/submodels/{id}`,
  `/submodels/{id}/$value`, paged with `limit` and `cursor`, ids base64url-encoded
  as the API says. Reading needs `read` on the view, as a person or an API token.
- A shell per entity: its id `urn:floormesh:aas:<view>:<entity>`, its asset the
  entity's `asset_id` (or `urn:floormesh:asset:<entity>`), and submodels:
  - the shells' own submodels, when the entity has one (the nameplate as its maker
    wrote it);
  - **Operational data** (`urn:floormesh:submodel:operational-data:1`): status,
    attributes the widget declares, metrics, as of now;
  - **Hourly totals** (`urn:floormesh:submodel:hourly-totals:1`): each total of the
    last 24 hours and the last 31 days, from `hourly_totals` (ADR-0048). It is ours,
    not IDTA's time series template, and says so.
- People's entities are never exported.

## Alternatives considered

- **Shells as attributes.** Simpler to read in expressions, but an entity has one
  owner; a second writer would make its state depend on who spoke last.
- **A shell store of its own (BaSyx's Java server) next to FloorMesh.** Another
  service to run; FloorMesh already has the database and the asset storage.
- **One AAS server for the whole instance.** Who may read what would need rules of
  its own; per view, the view's access rules apply as they are.
- **IDTA's time series template for totals.** Its structure for internal segments
  is more than a client needs to read hourly totals, and an approximation of it would
  claim a conformance it does not have.

## Consequences

- An entity without `asset_id` has no shell; a shell without a matching entity is kept
  and listed (Assets page), to be linked by setting the attribute at the source.
- The AAS server is as current as the live state: operational data is computed on
  each request; totals come from the hourly totals.
- XML packages cost a pass through `defusedxml` before BaSyx reads them.
