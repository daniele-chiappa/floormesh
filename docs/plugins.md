# Plugin guide

FloorMesh loads its extensions through Python entry points, so a third party
can ship one as a separate pip package without touching FloorMesh itself.
Install the package next to the backend and restart it. A plugin that fails
to load is reported (in the log, and for connectors in
`GET /api/connectors/types`); the other plugins keep working.

| Extension      | Entry point group                     | What it does                                            | Guide                                              |
| -------------- | ------------------------------------- | ------------------------------------------------------- | -------------------------------------------------- |
| Connector type | `floormesh.connectors`                | Brings data in (inbound) or sends events out (outbound) | [connectors.md](connectors.md#writing-a-connector) |
| Importer       | `floormesh.importers`                 | Reads a drawing format into shapes in site metres       | below                                              |
| Generator      | `floormesh.generators`                | Turns the shapes of a layer into scene primitives       | below                                              |
| Mesh generator | `floormesh.mesh_generators`           | Makes a widget's 3D model from parameters               | [below](#mesh-generators)                          |
| Widget package | a directory (`FLOORMESH_WIDGETS_DIR`) | How a kind of entity looks and behaves                  | [widgets.md](widgets.md)                           |

Plugins speak the same contracts as the core. They produce `EntityPatch`es
(connectors) and scene primitives (generators), and they are validated like
built-in code: an invalid patch or primitive is refused with a reason, never
passed on.

## A package

```
floormesh-ifc/
├── pyproject.toml
└── floormesh_ifc/
    ├── __init__.py
    ├── importer.py
    └── generators.py
```

```toml
[project]
name = "floormesh-ifc"
version = "0.1.0"
dependencies = ["floormesh>=0.1"]

[project.entry-points."floormesh.importers"]
ifc = "floormesh_ifc.importer:IfcImporter"

[project.entry-points."floormesh.generators"]
furniture = "floormesh_ifc.generators:FurnitureGenerator"

[project.entry-points."floormesh.connectors"]
my-fleet = "floormesh_ifc.fleet:FleetConnector"
```

The entry point name is what configuration refers to: a generator named
`furniture` is used as `generator: furniture` in a layer rule, and a connector type as
`type: my-fleet` in `connectors.yaml`.

## Importers

An importer reads one format, chosen by the source file's extension, and
returns shapes (`Polygon`, `LineString` or `Point`) in **site metres**, each
with its layer name and properties. It runs in a worker thread.

```python
from floormesh.mapping.importers import ImportResult, SourceImportError
from floormesh.mapping.manifest import SourceSpec
from floormesh.mapping.shapes import Shape


class IfcImporter:
    extensions = ("ifc",)

    def load(self, data: bytes, source: SourceSpec) -> ImportResult:
        try:
            model = parse_ifc(data)  # your parser
        except ValueError as error:
            raise SourceImportError(f"not a readable IFC file ({error})") from None
        result = ImportResult()
        for element in model.slabs():
            result.shapes.append(
                Shape(layer="floor", geometry=element.footprint(), properties={"id": element.guid})
            )
        if model.skipped:
            result.warnings.append(f"{model.skipped} elements without geometry were skipped")
        return result
```

- Apply `source.units`, `source.offset` and `source.rotation` (or the
  calibration), so that shapes land in the site frame of
  [ADR-0002](adr/0002-coordinate-system-and-units.md). The built-in importers
  show how (`floormesh.mapping.importers.svg`, `.dxf`).
- Raise `SourceImportError` with a message that says what to do. It reaches
  the editor as a build error.
- Set `sketch = True` on an importer whose shapes are drawn in the editor
  (the built-in `geojson` one): they are built after the drawings and never
  hidden by `suppress`.
- Properties become primitive properties (and generator parameters, see
  below): use them for ids, names and heights.

## Generators

A layer rule sends every shape of the matching layers to one generator, with
parameters from the rule (and the regex's named groups). A shape whose
`generator` property names a generator (as editor sketches do) goes to that
one instead. On a floor drawn from several files, a layer's shapes come in one
call per file, in the manifest's order, so that the editor can tell which file
made each primitive: a generator should turn shapes into primitives one by one,
as the built-in ones do. The generator
returns primitives: polygons, extrusions, polylines, instances or models.

```python
from collections.abc import Sequence
from typing import ClassVar

from floormesh.mapping.generators import GeneratorContext, GeneratorParams
from floormesh.mapping.primitives import ExtrusionPrimitive, Style
from floormesh.mapping.shapes import Shape


class FurnitureParams(GeneratorParams):
    height: float = 0.75
    color: str = "#b08d57"


class FurnitureGenerator:
    params_model: ClassVar = FurnitureParams

    def generate(
        self, shapes: Sequence[Shape], params: FurnitureParams, context: GeneratorContext
    ) -> list[ExtrusionPrimitive]:
        pieces = []
        for shape in shapes:
            if shape.kind != "polygon":
                context.warn("furniture needs closed outlines")
                continue
            pieces.append(
                ExtrusionPrimitive(
                    id=context.new_id(shape.properties.get("id")),
                    floor=context.floor,
                    layer=context.layer,
                    kind="furniture",
                    shape=tuple(shape.geometry.exterior.coords)[:-1],
                    holes=(),
                    base_z=0.0,
                    height=params.height,
                    style=Style(fill=params.color),
                )
            )
        return pieces
```

```yaml
layer_rules:
  - match: "(?i)^furniture$"
    generator: furniture
    params: { height: 0.8 }
```

- `params_model` validates the rule's `params`; unknown keys are errors.
- `context.new_id()` keeps primitive ids unique on the floor and prefers the
  shape's own id, so ids stay stable from one build to the next.
- `context.warn()` adds a build warning that editors see before publishing. FloorMesh's
  own generators pass what a phrasebook said (`WARNINGS.say(...)`), so that the editor
  writes it in the person's language; a plugin's plain English is shown as it is.
- Choose a semantic `kind` (`furniture`, `column`...). Views select layers by name
  or kind, and clients style by kind.
- Scenes are cached by a hash of the manifest and the files, and by the
  pipeline: FloorMesh's version and pipeline revision, and the name and version
  of every distribution that provides importers or generators. Release a plugin
  whose output changes with a new version: once it is installed, the next read
  of each published map builds its scenes again.

## Mesh generators

A mesh generator makes the 3D model of widgets that name it in
`view3d.fallback` ([widgets.md](widgets.md#procedural-models)). It declares
the parts of its pieces and its parameters, and builds pieces of mesh in
metres: z up, standing on the floor, the front towards `+x`.

```python
from typing import ClassVar

from pydantic import PositiveFloat

from floormesh.widgets.procedural import MeshParams, Piece
from floormesh.widgets.procedural.builtin import box


class BollardParams(MeshParams):
    height: PositiveFloat = 1.0


class BollardGenerator:
    """A bollard with a reflective band (parts `body`, `band`)."""

    title: ClassVar[str] = "Bollard"
    parts: ClassVar[tuple[str, ...]] = ("body", "band")
    params_model: ClassVar = BollardParams

    def build(self, params: BollardParams) -> list[Piece]:
        h = params.height
        return [
            Piece(box((0.2, 0.2, h), (0, 0, h / 2)), "#f2c230", "body"),
            Piece(box((0.21, 0.21, 0.08), (0, 0, h * 0.8)), "#ffffff", "band"),
        ]
```

```toml
[project.entry-points."floormesh.mesh_generators"]
bollard = "floormesh_site.meshes:BollardGenerator"
```

- The docstring is the description the studio shows.
- `params_model` validates the widget's `params` and those from entities;
  unknown keys are errors.
- A piece without a part (`Piece(mesh, colour)`) is never recoloured.
- Keep models small: every combination of parameters in use is a mesh the
  server builds and clients download.

## Connectors

See [connectors.md](connectors.md#writing-a-connector). In short:

- subclass `InboundConnector` (a supervised `run()` loop that emits patches)
  or `OutboundConnector` (a `handle(event)` for the bus events listed in the
  config);
- declare a Pydantic `config_model`; its JSON Schema is published for
  generated forms. Type every secret (a password, a token) as `SecretStr`:
  only references to it are then stored, and its value is never shown
  ([ADR-0032](adr/0032-connector-instances-in-the-database.md));
- report health through `self.health`.

For MQTT sources, try the declarative `mqtt-generic` type first
([ADR-0012](adr/0012-declarative-mqtt-connectors.md)). A plugin is for
protocols and computations a mapping cannot express.

## Testing a plugin

- Importers and generators are plain functions of their input: test them
  with a small file and assert on the shapes or primitives.
- Connectors run against a `ConnectorContext` built from an `Ingestor`, an
  `EntityStore` and an `EventBus`. The core's own tests do the same
  (`backend/tests/connectors`).
- Check that your entry points load: `ConnectorRegistry.discover().broken`,
  `ImporterRegistry.discover().broken` and `GeneratorRegistry.discover().broken`
  should be empty.
