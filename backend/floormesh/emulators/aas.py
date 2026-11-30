"""An AAS repository, emulated for demos and tests (ADR-0049).

`floormesh emulate aas FILE` serves the Asset Administration Shells of a site's
machines over the AAS API v3 (`floormesh.aas.repository`), for the `aas` connector
to read as it would read a real repository. Each machine of the file becomes a shell
with three submodels following IDTA's templates:

- the digital nameplate (IDTA 02006, version 2.0): its maker, product, serial number,
  year of construction;
- technical data (IDTA 02003, version 1.2): its general information and the
  technical properties of the file, each with its unit in its display name;
- handover documentation (IDTA 02004, version 1.2): its documents, each a PDF made
  up from its title and lines.

`--pack DIR` writes each shell as an AASX package instead (with Eclipse BaSyx), to
try an import. The shells' AAS JSON goes through BaSyx's reader in the tests. The web
application serving them is `floormesh.api.aas_repository.standalone_app`.
"""

import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Self

from pydantic import Field, model_validator

from floormesh.aas.repository import Json, without_empty
from floormesh.connectors.base import ConnectorConfig
from floormesh.core.types import Identifier
from floormesh.yamlio import load_yaml

NAMEPLATE: Final = "https://admin-shell.io/zvei/nameplate/2/0/Nameplate"
TECHNICAL_DATA: Final = "https://admin-shell.io/ZVEI/TechnicalData/Submodel/1/2"
HANDOVER: Final = "0173-1#01-AHF578#001"
PDF_TYPE: Final = "application/pdf"


class TechnicalProperty(ConnectorConfig):
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    """Its idShort (`RatedPower`)."""

    value: float | int | str
    unit: str | None = None


class EmulatedDocument(ConnectorConfig):
    title: str
    file: str = Field(pattern=r"^[A-Za-z0-9._-]+\.pdf$")
    class_name: str = "Operation"
    """Its VDI 2770 class (`Operation`, `Maintenance`, …)."""

    class_id: str = "03-02"
    lines: tuple[str, ...] = ()
    """What its page says, after the title."""


class EmulatedShell(ConnectorConfig):
    entity: Identifier
    """The entity it is for: its shell's id ends with it."""

    asset: str = Field(min_length=1)
    """Its asset's global id: the entity's `asset_id`."""

    manufacturer: str
    designation: str
    """The product's name (`MC-500 machining centre`)."""

    family: str | None = None
    product_type: str | None = None
    order_code: str | None = None
    serial: str
    year: int = Field(ge=1900, le=2100)
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    technical: tuple[TechnicalProperty, ...] = ()
    documents: tuple[EmulatedDocument, ...] = ()


class AasEmulator(ConnectorConfig):
    """An emulator's file."""

    host: str = "0.0.0.0"  # noqa: S104 (a container's port)
    port: int = Field(default=8081, ge=1, le=65535)
    prefix: str = Field(default="/api/v3.0", pattern=r"^(/[A-Za-z0-9._-]+)*$")
    """Where the API is served: the `aas` connector's `url` ends with it."""

    id_prefix: str = "urn:floormesh:demo"
    """Shells are `<id_prefix>:aas:<entity>`, submodels `<id_prefix>:sm:<entity>:<name>`."""

    shells: tuple[EmulatedShell, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> Self:
        for name in ("entity", "asset"):
            values = [getattr(s, name) for s in self.shells]
            if len(set(values)) != len(values):
                raise ValueError(f"shell {name}s must be unique")
        return self

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls.model_validate(load_yaml(path.read_text(encoding="utf-8")) or {})


@dataclass(frozen=True, slots=True)
class BuiltShell:
    shell: Json
    submodels: list[Json]
    files: dict[str, tuple[bytes, str]] = field(default_factory=dict)
    """By the value of their `File` elements."""

    def environment(self) -> Json:
        return {"assetAdministrationShells": [self.shell], "submodels": self.submodels}


def _semantic(value: str) -> Json:
    kind = "GlobalReference"
    return {"type": "ExternalReference", "keys": [{"type": kind, "value": value}]}


def _text(value: str) -> list[Json]:
    return [{"language": "en", "text": value}]


def _property(name: str, value: Any, value_type: str = "xs:string", **more: Any) -> Json:
    return {
        "modelType": "Property",
        "idShort": name,
        "valueType": value_type,
        "value": str(value),
        **more,
    }


def _mlp(name: str, value: str) -> Json:
    return {"modelType": "MultiLanguageProperty", "idShort": name, "value": _text(value)}


def _collection(name: str, elements: list[Json]) -> Json:
    return {"modelType": "SubmodelElementCollection", "idShort": name, "value": elements}


def _label(name: str) -> str:
    words: list[str] = []
    for char in name:
        if char.isupper() and words and not words[-1].isupper():
            words.append(char)
        elif words:
            words[-1] += char
        else:
            words.append(char)
    spaced = " ".join(words).replace("_", " ")
    return spaced[:1].upper() + spaced[1:].lower()


def _technical(item: TechnicalProperty) -> Json:
    value_type = (
        "xs:string"
        if isinstance(item.value, str)
        else "xs:int"
        if isinstance(item.value, int)
        else "xs:double"
    )
    more: Json = {}
    if item.unit:
        more["displayName"] = _text(f"{_label(item.name)} ({item.unit})")
    return _property(item.name, item.value, value_type, **more)


def pdf(lines: list[str]) -> bytes:
    """A one-page PDF saying `lines` (the first larger): enough for a demo's manual."""

    def escaped(text: str) -> str:
        safe = text.encode("latin-1", "replace").decode("latin-1")
        return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    stream = ["BT", "/F1 20 Tf", "72 760 Td"]
    for index, line in enumerate(lines):
        if index == 1:
            stream += ["/F1 12 Tf", "0 -36 Td"]
        elif index > 1:
            stream.append("0 -18 Td")
        stream.append(f"({escaped(line)}) Tj")
    stream.append("ET")
    content = "\n".join(stream).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)


def build(config: AasEmulator, machine: EmulatedShell) -> BuiltShell:
    """A machine's shell, its three submodels and the files they name."""
    base = config.id_prefix
    entity = machine.entity
    nameplate_elements = [
        _mlp("ManufacturerName", machine.manufacturer),
        _mlp("ManufacturerProductDesignation", machine.designation),
    ]
    if machine.family:
        nameplate_elements.append(_mlp("ManufacturerProductFamily", machine.family))
    if machine.product_type:
        nameplate_elements.append(_property("ManufacturerProductType", machine.product_type))
    if machine.order_code:
        nameplate_elements.append(_mlp("OrderCodeOfManufacturer", machine.order_code))
    nameplate_elements += [
        _property("SerialNumber", machine.serial),
        _property("YearOfConstruction", machine.year),
    ]
    if machine.country:
        nameplate_elements.append(_property("CountryOfOrigin", machine.country))
    general = [
        _property("ManufacturerName", machine.manufacturer),
        _mlp("ManufacturerProductDesignation", machine.designation),
    ]
    if machine.order_code:
        general.append(_property("ManufacturerOrderCode", machine.order_code))
    files: dict[str, tuple[bytes, str]] = {}
    documents = []
    for number, document in enumerate(machine.documents, start=1):
        path = f"/aasx/{entity}/{document.file}"
        files[path] = (pdf([document.title, machine.designation, *document.lines]), PDF_TYPE)
        documents.append(
            _collection(
                f"Document{number:02d}",
                [
                    _collection(
                        "DocumentId",
                        [
                            _property("DocumentDomainId", machine.manufacturer),
                            _property("ValueId", f"{entity}-{number:02d}"),
                            _property("IsPrimary", "true", "xs:boolean"),
                        ],
                    ),
                    _collection(
                        "DocumentClassification",
                        [
                            _property("ClassId", document.class_id),
                            _mlp("ClassName", document.class_name),
                            _property("ClassificationSystem", "VDI2770:2018"),
                        ],
                    ),
                    _collection(
                        "DocumentVersion",
                        [
                            _property("Language", "en"),
                            _property("DocumentVersionId", "1"),
                            _mlp("Title", document.title),
                            _property("StatusValue", "Released"),
                            _property("OrganizationName", machine.manufacturer),
                            {
                                "modelType": "File",
                                "idShort": "DigitalFile",
                                "contentType": PDF_TYPE,
                                "value": path,
                            },
                        ],
                    ),
                ],
            )
        )
    submodels: list[Json] = [
        {
            "modelType": "Submodel",
            "id": f"{base}:sm:{entity}:nameplate",
            "idShort": "Nameplate",
            "kind": "Instance",
            "semanticId": _semantic(NAMEPLATE),
            "submodelElements": nameplate_elements,
        },
        {
            "modelType": "Submodel",
            "id": f"{base}:sm:{entity}:technical-data",
            "idShort": "TechnicalData",
            "kind": "Instance",
            "semanticId": _semantic(TECHNICAL_DATA),
            "submodelElements": [
                _collection("GeneralInformation", general),
                _collection("TechnicalProperties", [_technical(t) for t in machine.technical]),
            ],
        },
    ]
    if documents:
        submodels.append(
            {
                "modelType": "Submodel",
                "id": f"{base}:sm:{entity}:handover-documentation",
                "idShort": "HandoverDocumentation",
                "kind": "Instance",
                "semanticId": _semantic(HANDOVER),
                "submodelElements": documents,
            }
        )
    shell = {
        "modelType": "AssetAdministrationShell",
        "id": f"{base}:aas:{entity}",
        "idShort": re.sub(r"\W", "_", f"{machine.product_type or 'Machine'}_{machine.serial}"),
        "assetInformation": {"assetKind": "Instance", "globalAssetId": machine.asset},
        "submodels": [
            {"type": "ModelReference", "keys": [{"type": "Submodel", "value": s["id"]}]}
            for s in submodels
        ],
    }
    return BuiltShell(shell, submodels, files)


class EmulatedRepository:
    """The emulator's shells, as an `AasSource`."""

    def __init__(self, built: list[BuiltShell]) -> None:
        self._shells = [without_empty(b.shell) for b in built]
        self._submodels = [without_empty(s) for b in built for s in b.submodels]
        self._files = {path: f for b in built for path, f in b.files.items()}

    async def shells(self) -> list[Json]:
        return self._shells

    async def submodels(self) -> list[Json]:
        return self._submodels

    async def submodel(self, submodel_id: str) -> Json | None:
        return next((s for s in self._submodels if s["id"] == submodel_id), None)

    async def attachment(self, submodel_id: str, path: str) -> tuple[bytes, str] | None:
        return self._files.get(path)


def package(built: BuiltShell) -> bytes:
    """A shell as an AASX package, with its files."""
    from basyx.aas.adapter import aasx
    from basyx.aas.adapter.json import read_aas_json_file

    objects = read_aas_json_file(io.StringIO(json.dumps(built.environment())), failsafe=False)
    files = aasx.DictSupplementaryFileContainer()  # type: ignore[no-untyped-call]
    for path, (data, content_type) in built.files.items():
        files.add_file(path, io.BytesIO(data), content_type)
    out = io.BytesIO()
    with aasx.AASXWriter(out) as writer:
        writer.write_aas(aas_ids=[built.shell["id"]], object_store=objects, file_store=files)
    return out.getvalue()


def pack(config: AasEmulator, directory: Path) -> list[Path]:
    """Each shell as `<entity>.aasx` in `directory`."""
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for machine in config.shells:
        target = directory / f"{machine.entity}.aasx"
        target.write_bytes(package(build(config, machine)))
        written.append(target)
    return written


def repository(config: AasEmulator) -> EmulatedRepository:
    return EmulatedRepository([build(config, m) for m in config.shells])
