"""The AAS API v3, read only (IDTA-01002; ADR-0049): what an AAS repository answers.

The operations of the read profiles (SSP-002) of the Asset Administration Shell
Repository and Submodel Repository service specifications over an `AasSource`, for
FloorMesh's own server per view and for the emulator (their routes:
`floormesh.api.aas_repository`):

- shells: all of them (`idShort`, `assetIds`), one, its reference, its asset
  information, its submodels' references, and each of its submodels as below;
- submodels: all of them (`idShort`, `semanticId`) and one, each also as metadata
  (without its elements), values only, a reference or idShort paths; its elements,
  all of them and one by its idShort path (`Docs.Manual`, `Readings[0]`), in the same
  four modifiers, and a `File` element's attachment;
- an environment of shells and submodels by their ids (`/serialization`, JSON);
- the profiles served (`/description`).

`level=core` leaves out what lies below the first level of elements, `extent=
withoutBlobValue` the values of `Blob`s. Identifiers in paths are base64url-encoded
(without padding, as the specification says, or with). Lists come in pages (`limit`,
at most 1,000, and the `cursor` the previous page gave). Errors are the
specification's `Result`: `{"messages": [...]}`; a request it cannot answer is a 400.
"""

import base64
import binascii
import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Final, Literal, Protocol, cast

PROFILES: Final = (
    "https://admin-shell.io/aas/API/3/0/AssetAdministrationShellRepositoryServiceSpecification/SSP-002",
    "https://admin-shell.io/aas/API/3/0/SubmodelRepositoryServiceSpecification/SSP-002",
)
PAGE: Final = 100
MAX_PAGE: Final = 1000

type Json = dict[str, Any]
type Level = Literal["deep", "core"]
type Extent = Literal["withBlobValue", "withoutBlobValue"]

CONTAINERS: Final = frozenset({"SubmodelElementCollection", "SubmodelElementList", "Entity"})
VALUES: Final = {
    "Property": ("value", "valueId"),
    "MultiLanguageProperty": ("value", "valueId"),
    "Range": ("min", "max"),
    "Blob": ("value",),
    "File": ("value",),
    "ReferenceElement": ("value",),
    "RelationshipElement": ("first", "second"),
    "AnnotatedRelationshipElement": ("first", "second", "annotations"),
    "SubmodelElementCollection": ("value",),
    "SubmodelElementList": ("value",),
    "Entity": ("statements", "globalAssetId", "specificAssetIds"),
    "BasicEventElement": ("observed",),
}
"""What an element's metadata leaves out: its value."""

NO_METADATA: Final = frozenset({"Capability", "Operation"})


class AasSource(Protocol):
    """Shells and submodels as AAS JSON, and the files `File` elements name."""

    async def shells(self) -> Sequence[Json]: ...

    async def submodels(self) -> Sequence[Json]: ...

    async def submodel(self, submodel_id: str) -> Json | None:
        """One submodel, without making the others."""
        ...

    async def attachment(self, submodel_id: str, path: str) -> tuple[bytes, str] | None:
        """A file's bytes and type, by the value of its `File` element."""
        ...


class AasError(Exception):
    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status
        self.text = text


def result(status: int, text: str) -> Json:
    """The specification's `Result`, for an error."""
    message = {
        "code": str(status),
        "messageType": "Error",
        "text": text,
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }
    return {"messages": [message]}


_BASE64URL: Final = re.compile(r"[A-Za-z0-9_-]+={0,2}")


def encode_id(identifier: str) -> str:
    """An identifier as a path takes it: base64url, without padding."""
    return base64.urlsafe_b64encode(identifier.encode()).decode().rstrip("=")


def decode_id(encoded: str) -> str:
    if not _BASE64URL.fullmatch(encoded):
        raise AasError(400, "an identifier is base64url-encoded")
    try:
        return base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode()
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise AasError(400, "an identifier is base64url-encoded") from None


def page(items: Sequence[Any], limit: int | None, cursor: str | None) -> Json:
    """A page of `items` and, when more follow, the cursor of the next."""
    start = 0
    if cursor:
        try:
            start = int(decode_id(cursor))
        except (AasError, ValueError):
            raise AasError(400, "not a cursor this server gave") from None
        if start < 0:
            raise AasError(400, "not a cursor this server gave")
    size = min(limit or PAGE, MAX_PAGE)
    found: Json = {"result": list(items[start : start + size]), "paging_metadata": {}}
    if start + size < len(items):
        found["paging_metadata"]["cursor"] = encode_id(str(start + size))
    return found


def _key(item: Json) -> str | None:
    keys = (item.get("semanticId") or {}).get("keys") or []
    return keys[0].get("value") if keys and isinstance(keys[0], dict) else None


def reference(submodel: Json) -> Json:
    return {"type": "ModelReference", "keys": [{"type": "Submodel", "value": submodel["id"]}]}


def _children(element: Json) -> list[Json] | None:
    kind = element.get("modelType")
    if kind in ("SubmodelElementCollection", "SubmodelElementList"):
        return [e for e in element.get("value") or [] if isinstance(e, dict)]
    if kind == "Entity":
        return [e for e in element.get("statements") or [] if isinstance(e, dict)]
    return None


def _elements(submodel: Json) -> list[Json]:
    return [e for e in submodel.get("submodelElements") or [] if isinstance(e, dict)]


_PATH: Final = re.compile(r"[^.\[\]]+(?:\.[^.\[\]]+|\[\d+\])*")
_STEP: Final = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def element_at(elements: list[Json], path: str) -> tuple[Json, list[Json]]:
    """The element at an idShort path (`Docs.Manual`, `Readings[0].Value`), and the
    elements from the first level down to it."""
    if not _PATH.fullmatch(path):
        raise AasError(400, f"not an idShort path: {path!r}")
    here: list[Json] | None = elements
    trail: list[Json] = []
    for match in _STEP.finditer(path):
        name, index = match.groups()
        found = None
        if here is not None and name is not None:
            found = next((e for e in here if e.get("idShort") == name), None)
        elif here is not None and int(index) < len(here):
            found = here[int(index)]
        if found is None:
            raise AasError(404, f"no element {path!r}")
        trail.append(found)
        here = _children(found)
    return trail[-1], trail


def paths(elements: list[Json], prefix: str = "", *, deep: bool = True) -> list[str]:
    """The idShort paths of elements, and of those below them when `deep`."""
    found = []
    for index, element in enumerate(elements):
        name = element.get("idShort")
        if prefix and name is None:
            here = f"{prefix}[{index}]"
        elif name is None:
            continue
        else:
            here = f"{prefix}.{name}" if prefix else str(name)
        found.append(here)
        inner = _children(element)
        if deep and inner:
            found += paths(inner, here)
    return found


def _strip(element: Json, extent: Extent | None, depth: int | None) -> Json:
    """An element as asked: without what lies `depth` levels below it, without blobs'
    values for `withoutBlobValue`."""
    shaped = dict(element)
    kind = element.get("modelType")
    if kind == "Blob" and extent == "withoutBlobValue":
        shaped.pop("value", None)
    key = "statements" if kind == "Entity" else "value"
    inner = _children(element)
    if inner is not None:
        if depth == 0:
            shaped.pop(key, None)
        else:
            nested = [_strip(e, extent, None if depth is None else depth - 1) for e in inner]
            if nested:
                shaped[key] = nested
    return shaped


def shaped_submodel(submodel: Json, level: Level | None, extent: Extent | None) -> Json:
    found = dict(submodel)
    depth = 0 if level == "core" else None
    elements = [_strip(e, extent, depth) for e in _elements(submodel)]
    if elements:
        found["submodelElements"] = elements
    return found


def shaped_element(element: Json, level: Level | None, extent: Extent | None) -> Json:
    return _strip(element, extent, 1 if level == "core" else None)


def metadata(item: Json) -> Json:
    """A submodel or an element without its values."""
    kind = item.get("modelType")
    if kind in NO_METADATA:
        raise AasError(400, f"a {kind} has no metadata")
    if kind == "Submodel":
        return {k: v for k, v in item.items() if k != "submodelElements"}
    return {k: v for k, v in item.items() if k not in VALUES.get(str(kind), ())}


_NUMBERS: Final = re.compile(
    r"xs:(decimal|integer|int|long|short|byte|unsigned\w+|positiveInteger|negativeInteger"
    r"|nonNegativeInteger|nonPositiveInteger|double|float)"
)


def _typed(value: Any, value_type: str | None) -> Any:
    if not isinstance(value, str) or value_type is None:
        return value
    if value_type == "xs:boolean":
        return value.strip().lower() in ("true", "1")
    if _NUMBERS.fullmatch(value_type):
        try:
            number = float(value)
        except ValueError:
            return value
        return int(number) if number.is_integer() and "." not in value else number
    return value


def value_only(element: Json, extent: Extent | None = None) -> Any:
    """An element's value in the ValueOnly serialization (IDTA-01001, part 2)."""
    kind = element.get("modelType")
    if kind == "Property":
        return _typed(element.get("value"), element.get("valueType"))
    if kind == "MultiLanguageProperty":
        return [{t.get("language"): t.get("text")} for t in element.get("value") or []]
    if kind == "Range":
        return {
            "min": _typed(element.get("min"), element.get("valueType")),
            "max": _typed(element.get("max"), element.get("valueType")),
        }
    if kind == "File":
        return {"contentType": element.get("contentType"), "value": element.get("value")}
    if kind == "Blob":
        found = {"contentType": element.get("contentType")}
        if extent != "withoutBlobValue":
            found["value"] = element.get("value")
        return found
    if kind == "ReferenceElement":
        return element.get("value")
    if kind in ("RelationshipElement", "AnnotatedRelationshipElement"):
        return {"first": element.get("first"), "second": element.get("second")}
    if kind == "SubmodelElementCollection":
        return values(_children(element) or [], extent)
    if kind == "SubmodelElementList":
        return [value_only(e, extent) for e in _children(element) or []]
    if kind == "Entity":
        return {
            "statements": values(_children(element) or [], extent),
            "entityType": element.get("entityType"),
            "globalAssetId": element.get("globalAssetId"),
        }
    return None


def values(elements: list[Json], extent: Extent | None = None) -> Json:
    """Elements by idShort, each as its ValueOnly value (those without one left out)."""
    found: Json = {}
    for element in elements:
        name = element.get("idShort")
        if name and element.get("modelType") not in ("Operation", "Capability"):
            found[name] = value_only(element, extent)
    return found


def named_value(element: Json, extent: Extent | None = None) -> Any:
    """One element's value as ValueOnly gives it alone: under its idShort."""
    name = element.get("idShort")
    value = value_only(element, extent)
    return {name: value} if name else value


def element_reference(submodel_id: str, trail: list[Json]) -> Json:
    """A reference to an element: its submodel, then each element down to it."""
    keys = [{"type": "Submodel", "value": submodel_id}]
    parent: Json | None = None
    for element in trail:
        if parent is not None and parent.get("modelType") == "SubmodelElementList":
            value = str((_children(parent) or []).index(element))
        else:
            value = str(element.get("idShort"))
        keys.append({"type": str(element.get("modelType")), "value": value})
        parent = element
    return {"type": "ModelReference", "keys": keys}


def _asset_ids(encoded: str | None) -> list[tuple[str, str]]:
    if not encoded:
        return []
    try:
        asked = json.loads(decode_id(encoded))
    except ValueError:
        raise AasError(400, "assetIds is a base64url-encoded JSON list") from None
    items = asked if isinstance(asked, list) else [asked]
    return [
        (str(i.get("name")), str(i.get("value")))
        for i in items
        if isinstance(i, dict) and "name" in i and "value" in i
    ]


def _has_asset(shell: Json, wanted: list[tuple[str, str]]) -> bool:
    info = shell.get("assetInformation") or {}
    ids = {("globalAssetId", str(info.get("globalAssetId")))}
    ids |= {(str(s.get("name")), str(s.get("value"))) for s in info.get("specificAssetIds") or []}
    return all(w in ids for w in wanted)


class AasApi:
    """The read-only operations over an `AasSource`, as the routes answer them (errors
    raised as `AasError`)."""

    def __init__(self, source: AasSource) -> None:
        self.source = source

    # --- shells

    async def shell(self, aas: str) -> Json:
        wanted = decode_id(aas)
        for shell in await self.source.shells():
            if shell.get("id") == wanted:
                return shell
        raise AasError(404, f"no shell {wanted!r}")

    async def _shells(self, id_short: str | None, asset_ids: str | None) -> list[Json]:
        wanted = _asset_ids(asset_ids)
        return [
            s
            for s in await self.source.shells()
            if (id_short is None or s.get("idShort") == id_short) and _has_asset(s, wanted)
        ]

    async def shells(
        self,
        limit: int | None = None,
        cursor: str | None = None,
        id_short: str | None = None,
        asset_ids: str | None = None,
    ) -> Json:
        return page(await self._shells(id_short, asset_ids), limit, cursor)

    async def shell_references(
        self,
        limit: int | None = None,
        cursor: str | None = None,
        id_short: str | None = None,
        asset_ids: str | None = None,
    ) -> Json:
        found = [shell_reference(s) for s in await self._shells(id_short, asset_ids)]
        return page(found, limit, cursor)

    async def asset_information(self, aas: str) -> Json:
        info: Json = (await self.shell(aas)).get("assetInformation") or {}
        return info

    async def submodel_refs(self, aas: str, limit: int | None, cursor: str | None) -> Json:
        return page((await self.shell(aas)).get("submodels") or [], limit, cursor)

    async def shell_submodel(self, aas: str, sm: str) -> Json:
        """A submodel through its shell: one the shell refers to."""
        shell = await self.shell(aas)
        wanted = decode_id(sm)
        refers = any(
            (r.get("keys") or [{}])[-1].get("value") == wanted for r in shell.get("submodels") or []
        )
        if not refers:
            raise AasError(404, f"the shell has no submodel {wanted!r}")
        return await self.submodel(sm)

    # --- submodels

    async def submodel(self, sm: str) -> Json:
        wanted = decode_id(sm)
        found = await self.source.submodel(wanted)
        if found is None:
            raise AasError(404, f"no submodel {wanted!r}")
        return found

    async def _submodels(self, id_short: str | None, semantic_id: str | None) -> list[Json]:
        semantic = decode_id(semantic_id) if semantic_id else None
        return [
            s
            for s in await self.source.submodels()
            if (id_short is None or s.get("idShort") == id_short)
            and (semantic is None or _key(s) == semantic)
        ]

    async def submodels(
        self,
        limit: int | None = None,
        cursor: str | None = None,
        id_short: str | None = None,
        semantic_id: str | None = None,
        level: Level | None = None,
        extent: Extent | None = None,
        modifier: str = "",
    ) -> Json:
        found = await self._submodels(id_short, semantic_id)
        if modifier == "$path":
            all_paths = [p for s in found for p in paths(_elements(s), deep=level != "core")]
            return page(all_paths, limit, cursor)
        listed = page(found, limit, cursor)
        listed["result"] = [
            submodel_as(s, modifier or None, level, extent) for s in listed["result"]
        ]
        return listed

    async def elements(
        self,
        submodel: Json,
        limit: int | None,
        cursor: str | None,
        level: Level | None = None,
        extent: Extent | None = None,
        modifier: str | None = None,
    ) -> Json:
        """A submodel's elements, a page at a time."""
        top = _elements(submodel)
        if modifier == "$path":
            found = []
            for element in top:
                found += paths([element], deep=level != "core")
            return page(found, limit, cursor)
        listed = page(top, limit, cursor)
        listed["result"] = [
            element_as(submodel["id"], e, [e], modifier, level, extent) for e in listed["result"]
        ]
        return listed

    async def element(
        self,
        submodel: Json,
        path: str,
        modifier: str | None = None,
        level: Level | None = None,
        extent: Extent | None = None,
    ) -> Any:
        found, trail = element_at(_elements(submodel), path)
        return element_as(submodel["id"], found, trail, modifier, level, extent, path)

    async def attachment(self, submodel: Json, path: str) -> tuple[bytes, str, str]:
        """A `File` element's file: its bytes, type and name."""
        element, _ = element_at(_elements(submodel), path)
        if element.get("modelType") != "File" or not element.get("value"):
            raise AasError(404, f"{path!r} is not a File with a value")
        found = await self.source.attachment(submodel["id"], str(element["value"]))
        if found is None:
            raise AasError(404, f"no file for {path!r}")
        name = str(element["value"]).rsplit("/", 1)[-1].replace('"', "") or "file"
        return found[0], found[1], name

    # --- environments

    async def serialization(self, aas_ids: Sequence[str], submodel_ids: Sequence[str]) -> Json:
        """An environment of shells and submodels by their ids (all of them without)."""
        shells_wanted = {decode_id(i) for i in aas_ids}
        submodels_wanted = {decode_id(i) for i in submodel_ids}
        everything = not shells_wanted and not submodels_wanted
        shells = [
            s for s in await self.source.shells() if everything or s.get("id") in shells_wanted
        ]
        if everything:
            submodels = list(await self.source.submodels())
        else:
            submodels = [
                found
                for i in sorted(submodels_wanted)
                if (found := await self.source.submodel(i)) is not None
            ]
        environment: Json = {}
        if shells:
            environment["assetAdministrationShells"] = shells
        if submodels:
            environment["submodels"] = submodels
        return environment


def shell_reference(shell: Json) -> Json:
    keys = [{"type": "AssetAdministrationShell", "value": shell["id"]}]
    return {"type": "ModelReference", "keys": keys}


def submodel_as(
    submodel: Json, modifier: str | None, level: Level | None, extent: Extent | None
) -> Any:
    """A submodel as a modifier asks: itself, `$metadata`, `$value`, `$reference`, `$path`."""
    if modifier is None:
        return shaped_submodel(submodel, level, extent)
    if modifier == "$metadata":
        return metadata(submodel)
    if modifier == "$value":
        return values(_elements(shaped_submodel(submodel, level, extent)), extent)
    if modifier == "$reference":
        return reference(submodel)
    if modifier == "$path":
        return paths(_elements(submodel), deep=level != "core")
    raise AasError(400, f"no modifier {modifier!r}")


def element_as(
    submodel_id: str,
    element: Json,
    trail: list[Json],
    modifier: str | None,
    level: Level | None,
    extent: Extent | None,
    path: str | None = None,
) -> Any:
    """An element as a modifier asks: itself, `$metadata`, `$value`, `$reference`, `$path`."""
    if modifier is None:
        return shaped_element(element, level, extent)
    if modifier == "$metadata":
        return metadata(element)
    if modifier == "$value":
        return named_value(shaped_element(element, level, extent), extent)
    if modifier == "$reference":
        return element_reference(submodel_id, trail)
    if modifier == "$path":
        if element.get("modelType") not in CONTAINERS:
            raise AasError(400, f"a {element.get('modelType')} has no idShort paths below it")
        here = path or str(element.get("idShort"))
        return [here, *paths(_children(element) or [], here, deep=level != "core")]
    raise AasError(400, f"no modifier {modifier!r}")


def without_empty[T](item: T) -> T:
    """AAS JSON has no empty lists (the schema's `minItems: 1`): left out, as unset."""
    if isinstance(item, dict):
        kept = {k: without_empty(v) for k, v in item.items() if not (isinstance(v, list) and not v)}
        return cast("T", kept)
    if isinstance(item, list):
        return cast("T", [without_empty(v) for v in item])
    return item
