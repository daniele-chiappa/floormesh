"""AASX packages, read safely (ADR-0049).

An AASX is a zip (an OPC package) holding an AAS environment (shells, submodels)
as XML or JSON, and supplementary files: manuals, pictures. One comes from a
machine's maker, or anyone: before Eclipse BaSyx reads it, the zip is checked
here, and the package is refused, as a whole, when a check fails:

- at most `max_parts` parts, none outside the package (no absolute path, no `..`);
- each part at most `max_part` bytes unpacked, the whole at most `max_unpacked`,
  and no part unpacking to more than `max_ratio` times its packed size (a zip bomb);
- no part in pieces (an OPC part may be split into `[n].piece` items, which the OPC
  reader puts together again: a piece is no XML a check could parse);
- every part BaSyx may read as XML, by its name (`.xml`, `.rels`, `.psmdcp`) or by the
  content type `[Content_Types].xml` gives it, parsed first without DTDs, entities or
  external references (`defusedxml`): BaSyx reads XML with lxml, which would resolve
  them, and takes a part for XML by its content type, whatever its name.

What comes out is each shell with its submodels as AAS JSON, and the files its
submodels' `File` elements name, with their bytes.
"""

import io
import json
import posixpath
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Final

import defusedxml.ElementTree
from defusedxml import DefusedXmlException

MAX_PARTS: Final = 1000
MAX_PART: Final = 64 * 1024 * 1024
MAX_UNPACKED: Final = 256 * 1024 * 1024
MAX_RATIO: Final = 100

XML_NAMES: Final = (".xml", ".rels", ".psmdcp")
PIECE: Final = re.compile(r"/\[\d+\](.last)?.piece$", re.IGNORECASE | re.DOTALL)
"""An item of a part in pieces, as the OPC reader of BaSyx (pyecma376-2) knows one."""


class PackageError(ValueError):
    """A package refused: what is wrong with it, for whoever sent it."""


@dataclass(frozen=True, slots=True)
class Limits:
    max_parts: int = MAX_PARTS
    max_part: int = MAX_PART
    max_unpacked: int = MAX_UNPACKED
    max_ratio: int = MAX_RATIO


DEFAULT: Final = Limits()


@dataclass(frozen=True, slots=True)
class ShellFile:
    path: str
    """As the submodel names it (`/aasx/docs/manual.pdf`)."""

    content_type: str
    data: bytes


@dataclass(frozen=True, slots=True)
class Shell:
    id: str
    id_short: str | None
    global_asset_id: str | None
    environment: dict[str, Any]
    """The shell and its submodels, as AAS JSON (`assetAdministrationShells`, `submodels`)."""

    files: list[ShellFile] = field(default_factory=list)


def check_zip(data: bytes, limits: Limits = DEFAULT) -> None:
    """Refuse a package whose zip could hurt whoever unpacks it."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise PackageError("not an AASX package (not a zip)") from None
    with archive:
        parts = archive.infolist()
        if len(parts) > limits.max_parts:
            raise PackageError(f"{len(parts)} parts: at most {limits.max_parts}")
        unpacked = 0
        for part in parts:
            name = part.filename
            normal = posixpath.normpath(name)
            if (
                name.startswith(("/", "\\"))
                or "\\" in name
                or normal.startswith("..")
                or ":" in name
            ):
                raise PackageError(f"a part outside the package: {name!r}")
            if part.file_size > limits.max_part:
                raise PackageError(f"{name!r} is larger than {limits.max_part} bytes")
            if part.file_size > max(1, part.compress_size) * limits.max_ratio:
                raise PackageError(f"{name!r} unpacks to too much for its size")
            unpacked += part.file_size
            if unpacked > limits.max_unpacked:
                raise PackageError(f"more than {limits.max_unpacked} bytes unpacked")
        for part in parts:
            if PIECE.search("/" + part.filename):
                raise PackageError(f"{part.filename!r} is a piece of a part: refused")
        for part in parts:
            if part.filename.lower().endswith(XML_NAMES):
                _screen(part.filename, archive.read(part))
        # [Content_Types].xml is checked by now: the OPC reader parses it for the types.
        for name in _typed_xml(data):
            if not name.lower().endswith(XML_NAMES):
                _screen(name, archive.read(name))


def _screen(name: str, data: bytes) -> None:
    """Refuse an XML part with a DTD, entities or external references, or not XML."""
    try:
        defusedxml.ElementTree.fromstring(
            data, forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
    except DefusedXmlException:
        raise PackageError(f"{name!r} declares a DTD or entities: refused") from None
    except defusedxml.ElementTree.ParseError:
        raise PackageError(f"{name!r} is not well-formed XML") from None


def _is_xml(content_type: str) -> bool:
    """An XML content type: wider than BaSyx's own test (`text/xml`, `application/xml`)."""
    media = content_type.split(";")[0].strip().lower()
    return media in ("text/xml", "application/xml") or media.endswith("+xml")


def _typed_xml(data: bytes) -> list[str]:
    """The zip items of the parts typed XML, as BaSyx's own OPC reader finds them."""
    from basyx.aas.adapter import aasx

    try:
        with aasx.AASXReader(io.BytesIO(data), failsafe=True) as reader:
            parts = list(reader.reader.list_parts(include_rels_parts=True))
    except (ValueError, KeyError, OSError) as error:
        raise PackageError(f"not an AASX package BaSyx reads: {error}") from None
    return [item.removeprefix("/") for item, content_type in parts if _is_xml(content_type)]


def read_package(data: bytes, limits: Limits = DEFAULT) -> list[Shell]:
    """The shells of a package, checked first (`PackageError` when refused)."""
    check_zip(data, limits)
    from basyx.aas import model
    from basyx.aas.adapter import aasx
    from basyx.aas.adapter.json import json_serialization

    objects: model.DictIdentifiableStore[model.Identifiable] = model.DictIdentifiableStore()
    files = aasx.DictSupplementaryFileContainer()  # type: ignore[no-untyped-call]
    try:
        with aasx.AASXReader(io.BytesIO(data), failsafe=True) as reader:
            reader.read_into(objects, files)
    except (ValueError, KeyError, OSError) as error:
        raise PackageError(f"not an AASX package BaSyx reads: {error}") from None
    shells = [o for o in objects if isinstance(o, model.AssetAdministrationShell)]
    if not shells:
        raise PackageError("no Asset Administration Shell in the package")
    found = []
    for shell in shells:
        submodels = []
        for reference in shell.submodel:
            key = reference.key[0].value if reference.key else None
            submodel = objects.get(key) if key else None
            if isinstance(submodel, model.Submodel):
                submodels.append(submodel)
        environment = json.loads(
            json_serialization.object_store_to_json(
                model.DictIdentifiableStore([shell, *submodels])
            )
        )
        found.append(
            Shell(
                id=shell.id,
                id_short=shell.id_short,
                global_asset_id=shell.asset_information.global_asset_id,
                environment=environment,
                files=list(_files(submodels, files)),
            )
        )
    return found


def _files(submodels: list[Any], files: Any) -> Iterator[ShellFile]:
    """The files the submodels' `File` elements name, those the package holds."""
    from basyx.aas import model

    seen: set[str] = set()

    def walk(elements: Any) -> Iterator[Any]:
        for element in elements:
            yield element
            if isinstance(element, model.SubmodelElementCollection | model.SubmodelElementList):
                yield from walk(element.value)

    for submodel in submodels:
        for element in walk(submodel.submodel_element):
            if not isinstance(element, model.File) or not element.value or element.value in seen:
                continue
            if element.value not in files:
                continue  # a URL, or a file the package does not hold
            seen.add(element.value)
            out = io.BytesIO()
            files.write_file(element.value, out)
            yield ShellFile(
                element.value,
                element.content_type or files.get_content_type(element.value),
                out.getvalue(),
            )
