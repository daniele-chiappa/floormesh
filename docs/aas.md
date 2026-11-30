# The Asset Administration Shell

The Asset Administration Shell (AAS, IEC 63278) is Industrie 4.0's digital twin: for
each asset, a shell with submodels (its digital nameplate, its technical data, its
documents), in a metamodel (IDTA-01001), an HTTP API (IDTA-01002) and a package
format, AASX (IDTA-01005). FloorMesh reads shells and shows them beside the
entities they describe, and serves its own entities as shells to other systems
([ADR-0049](adr/0049-asset-administration-shell.md)).

## Shells beside entities

A shell belongs to the entity whose `asset_id` attribute is its asset's global id
(`assetInformation.globalAssetId`). It is shown beside the entity, never merged into
its attributes: an entity belongs to the source that reports it, and the shell is
another one's word. An entity without `asset_id` has no shell; a shell without a
matching entity is kept, and listed, until one says it is its.

The `asset_id` comes with the entity, from whatever reports it: a connector's
mapping or attributes (`attributes: {asset_id: …}` of a `modbus` device), or, for a
station drawn on a map, its fixture's `asset_id`
([shop-floor.md](shop-floor.md#stations-workbenches-time-clocks-sirens)).

### AASX packages

Administrators import a machine maker's AASX package on the **Assets** page, which
lists every shell with where it came from and the entities it is for, or through the
API:

```sh
curl -X POST https://floormesh.example.com/api/aas/shells \
  -H 'X-FloorMesh-Request: 1' -H 'content-type: application/asset-administration-shell-package+xml' \
  --data-binary @press-1.aasx -b session.cookie
```

Each shell of the package is added, or replaces the shell of the same id, with its
submodels; the files its submodels' `File` elements name (manuals, pictures) go to
the asset storage. A package is read only once it has passed these checks, and is
refused whole when one fails:

- at most `FLOORMESH_MAX_UPLOAD_MB`;
- at most 1,000 parts, none outside the package (no absolute path, no `..`);
- each part at most 64 MB unpacked, the whole at most 256 MB, and none unpacking to
  more than 100 times its packed size;
- no part in pieces (`[0].piece`, `[1].last.piece`: OPC allows it, AASX tools do not
  write it);
- every part Eclipse BaSyx may read as XML free of DTDs and entities, checked with
  `defusedxml` before BaSyx reads it with lxml: a part is XML by its name (`.xml`,
  `.rels`, `.psmdcp`) or by the content type `[Content_Types].xml` gives it, as BaSyx
  takes it, whatever its name.

| Endpoint                          | What                                                        |
| --------------------------------- | ----------------------------------------------------------- |
| `GET /api/aas/shells`             | Every shell, its submodels, files and the entities it is for |
| `POST /api/aas/shells`            | Import an AASX package, sent as the body                     |
| `DELETE /api/aas/shells/{id}`     | Delete a shell (its id base64url-encoded, as the AAS API does) |

All three are for instance administrators.

### From an AAS repository

An `aas` connector reads a repository's shells, their submodels and their files
every hour, or as often as it is told ([connectors.md](connectors.md#aas-inbound)).
They are kept as an imported package's are, with the connector as their source
(`connector:<id>`): the repository's shells replace those of the same id, and one
the repository no longer has is deleted. Shells imported by hand, or read by
another connector, are left as they are.

### An entity's shell

`GET /api/views/{view}/entities/{entity}/shell` gives the shell of an entity the view
shows: the shell and its submodels as AAS JSON, and its files;
`GET …/shell/file?path=/aasx/docs/manual.pdf` one of the files, shown when it is a
PDF or a picture and downloaded otherwise. Whoever reads the view reads them.

### The Asset tab

An entity with an `asset_id` has two tabs in its window: **Now**, what the window
always showed, and **Asset**, its shell, read when the tab is opened. Submodels are
sections, the nameplate first and open:

- the **digital nameplate** (IDTA 02006) and **technical data** (IDTA 02003), as
  rows: each element's display name, or its idShort spaced out, and its value (a
  range as its bounds); collections are groups of rows. The first picture of either
  is the asset's;
- the **handover documentation** (IDTA 02004, VDI 2770) as its documents: each
  one's title and files;
- any other submodel as rows.

A section shows at most 500 rows, or 500 documents. A text in several languages (a
display name, a `MultiLanguageProperty`) is shown in the first of the reader's
languages, as the browser lists them, that it has: with the same tag, else another
of the same language (`de-DE` for a reader's `de-CH`). Else in English, else the
first. The tab follows the browser when its languages change.

Submodels are told apart by their semantic id (or their idShort, when they have
none). Files the shell holds open from the server; a file named by a URL links to
it; one the package did not hold is named, "not held". Share links have no Asset
tab.

## FloorMesh as an AAS server

Each view is an AAS repository of the entities it shows whose widget exports them:

```yaml
# widget.yaml
aas: { export: true }
```

Its base URL is `/api/views/{view}/aas/v3`, with the read routes below. Reading it
needs `read` on the view, as a person (the session cookie) or an API token
(`Authorization: Bearer …`, [api-tokens.md](api-tokens.md)); share links do not
reach it. What the view shows is what is exported: its filters and the attributes
it lets through, and never people (people's entities, and attributes of type
`person`).

```sh
curl -s -H "Authorization: Bearer $TOKEN" \
  https://floormesh.example.com/api/views/production/aas/v3/shells?limit=10
```

Each entity is a shell:

- its id `urn:floormesh:aas:<view>:<entity>`, its idShort the entity's id (letters,
  digits and `_`), its display name the entity's id;
- its asset the entity's `asset_id`, or `urn:floormesh:asset:<entity>`; its asset
  type the entity's kind;
- its submodels:
  - the submodels of the entity's own shell, when it has one (imported or read by a
    connector), as their maker wrote them, files and all;
  - **Operational data** (`urn:floormesh:sm:<view>:<entity>:operational-data`,
    semantic id `urn:floormesh:submodel:operational-data:1`): `AsOf`, `Kind`,
    `Status`, `Position` (`Floor`, `X`, `Y`), `Attributes` (those the widget
    declares) and `Metrics`, as of the request;
  - **Hourly totals** (`…:hourly-totals`, semantic id
    `urn:floormesh:submodel:hourly-totals:1`), when the widget keeps totals
    ([ADR-0048](adr/0048-energy.md)): for each total, its `Unit`, `LastHours` (the
    last 24 hours, UTC, the current one last) and `LastDays` (the last 31 days in the
    site's time zone, today last), each record with its `Start` or `Day`, its `Value`
    and its `Coverage` (the share of it measured, 0 to 1). A period without readings
    has no `Value`: never a zero it did not measure. This submodel is FloorMesh's
    own, not IDTA's time series template (02008).
  - **OEE** (`…:oee`, semantic id `urn:floormesh:submodel:oee:1`), when the widget
    has `oee` ([oee.md](oee.md)): `LastHours` and `LastDays` as above, each record
    with its time `Planned`, `Run`, `Setup`, `Stopped`, `ShortStops` and
    `Unaccounted` in seconds, its `Pieces` and `Scrap`, and its `Availability`,
    `Performance`, `Quality` and `OEE` (a period with no time has none of these);
    `StoppedByReason`, the seconds stopped over the 31 days by reason
    (`unspecified`: none given). FloorMesh's own too.

## The demo's machines

The demo plant's five machining centres (`wb-m1` to `wb-m5` on the production
hall) and its three presses (`PR-1` to `PR-3`, read over OPC UA, [opcua.md](opcua.md))
have shells: the centres' workbenches' fixtures carry `asset_id`, the presses have it
from their Machinery nameplate (`ProductInstanceUri`), and the `twins` connector reads
the shells from an AAS repository. In the development stack that
repository is `aas-emulator`: `floormesh emulate aas FILE` serves the machines of
[`emulators/aas.yaml`](../examples/sites/demo-plant/emulators/aas.yaml) over the
AAS API v3, each a shell with three submodels made after IDTA's templates:

- the digital nameplate (IDTA 02006, 2.0): maker, product designation, family,
  type, order code, serial number, year of construction, country of origin;
- technical data (IDTA 02003, 1.2): general information and the machine's
  technical properties, each unit in its display name (`Rated power (kW)`);
- handover documentation (IDTA 02004, 1.2): documents classified after VDI 2770,
  each a one-page PDF made up from its title and lines.

The maker and its products are made up. The emulator serves the read routes of
the AAS API v3 (below) at `prefix` (`/api/v3.0`) and port 8081, and nothing else;
`--pack DIR` writes each shell as an AASX package instead, to try an import on the
Assets page. In a `docker compose run --rm` container, write them to a folder of the
repository: the container's `/tmp` goes with it. `data/` is not in git, and the
folder is made if missing:

```sh
docker compose run --rm tools bash -c \
  'cd backend && uv run floormesh emulate aas ../examples/sites/demo-plant/emulators/aas.yaml --pack ../data/aasx'
```

## The read routes

FloorMesh's AAS repositories, the views' and the emulator's, answer the read profiles
(SSP-002) of the AAS API v3's Asset Administration Shell Repository and Submodel
Repository service specifications:

| Route                                         | What                                                     |
| --------------------------------------------- | -------------------------------------------------------- |
| `GET /shells`, `/shells/$reference`           | Shells, or references to them, a page at a time (`idShort`, `assetIds`) |
| `GET /shells/{id}`, `…/$reference`            | A shell, a reference to it                               |
| `GET /shells/{id}/asset-information`          | Its asset information (no thumbnail: a 404)              |
| `GET /shells/{id}/submodel-refs`              | Its submodels' references, a page at a time              |
| `GET /shells/{id}/submodels/{sm}/…`           | Each of its submodels, with every route of a submodel below |
| `GET /submodels`, `/submodels/{modifier}`     | Submodels, a page at a time (`idShort`, `semanticId`)    |
| `GET /submodels/{sm}`, `…/{modifier}`         | A submodel                                               |
| `GET /submodels/{sm}/submodel-elements`, `…/{modifier}` | Its elements, a page at a time                 |
| `GET /submodels/{sm}/submodel-elements/{path}`, `…/{modifier}` | An element by its idShort path (`Docs.Manual`, `List[0]`) |
| `GET …/submodel-elements/{path}/attachment`   | A `File` element's file                                  |
| `GET /serialization`                          | An environment (JSON) of shells and submodels by their ids (`aasIds`, `submodelIds`; all of them without); no concept descriptions, which FloorMesh does not keep (`includeConceptDescriptions` is accepted and changes nothing) |
| `GET /description`                            | The profiles served                                      |

The modifiers are `$metadata` (without values: a submodel without its elements),
`$value` (the ValueOnly serialization; an element alone under its idShort),
`$reference` (a model reference to it) and `$path` (idShort paths: a submodel's
elements', or a collection's, a list's or an entity's and those below it).
`level=core` leaves out what lies below the first level of elements, `extent=
withoutBlobValue` the values of `Blob`s.

Identifiers in paths are base64url-encoded, without padding (with is accepted).
Pages hold `limit` items (100 by default, at most 1,000); `paging_metadata.cursor`
asks for the next. Lists are never empty in AAS JSON: an empty one is left out.
Errors are the specification's `Result`
(`{"messages": [{"code": "404", "messageType": "Error", "text": …}]}`), a request
the server cannot read a 400.

### Conformance

The test suite runs IDTA's test engines ([aas-test-engines](https://github.com/admin-shell-io/aas-test-engines),
Apache-2.0) on both read profiles, against the emulator and against a view, and reads
every shell and submodel a view serves with Eclipse BaSyx's strict JSON decoder. To
run the engines against a running server by hand:

```sh
docker compose run --rm tools bash -c 'cd backend && uv run aas_test_engines check_server \
  http://aas-emulator:8081/api/v3.0 \
  https://admin-shell.io/aas/API/3/0/SubmodelRepositoryServiceSpecification/SSP-002'
```

A view's repository needs a token, which the engines' `--header` does not send as of
version 1.0.3: `tests/aas/conformance.py` shows how to run them from Python instead.
