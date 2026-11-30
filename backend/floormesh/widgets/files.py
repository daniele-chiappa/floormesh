"""The files of a widget package: which may be used, their limits, and SVG safety (ADR-0018).

Icons and badges are SVG. Icons are only triangulated by the server, but
badges are served to browsers, and both can be downloaded from the studio, so
neither may carry anything a browser would run or fetch: scripts, event
handlers, embedded documents, references to other files or sites. Templates are
UTF-8 text that clients render and sanitize themselves (spec §9.4).
"""

import re
from pathlib import PurePosixPath
from typing import Final
from xml.etree.ElementTree import ParseError

from defusedxml import DefusedXmlException, ElementTree

from floormesh.widgets.meshes import MeshError, check_model
from floormesh.widgets.models import MAX_PARTS

MAX_TEMPLATE_BYTES: Final = 64 * 1024
MAX_FILE_BYTES: Final = 5 * 1024 * 1024
MAX_FILES: Final = 64
"""Files per widget version."""

NAME_PATTERN: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
TEMPLATE_SUFFIXES: Final = (".html", ".htm", ".mustache", ".txt")
CONTENT_TYPES: Final = {
    ".svg": "image/svg+xml",
    ".glb": "model/gltf-binary",
    **dict.fromkeys(TEMPLATE_SUFFIXES, "text/plain; charset=utf-8"),
}

_FORBIDDEN_ELEMENTS: Final = frozenset(
    {
        "script",
        "foreignobject",
        "iframe",
        "embed",
        "object",
        "audio",
        "video",
        "handler",
        "listener",
    }
)
_EXTERNAL_CSS: Final = re.compile(r"@import|url\(\s*['\"]?\s*(?!#)", re.IGNORECASE)


def suffix(name: str) -> str:
    return PurePosixPath(name).suffix.lower()


def content_type(name: str) -> str | None:
    """The media type a file is stored and served with; `None` if it cannot be used."""
    return CONTENT_TYPES.get(suffix(name))


def size_limit(name: str) -> int:
    return MAX_TEMPLATE_BYTES if suffix(name) in TEMPLATE_SUFFIXES else MAX_FILE_BYTES


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def svg_problems(data: bytes) -> list[str]:
    """Why an SVG file cannot be used (empty if it can)."""
    try:
        root = ElementTree.fromstring(data)
    except (ParseError, DefusedXmlException) as error:
        return [f"not a readable SVG file ({error})"]
    if _local(root.tag) != "svg":
        return ["its root element is not <svg>"]
    problems: set[str] = set()
    for element in root.iter():
        tag = _local(element.tag)
        if tag in _FORBIDDEN_ELEMENTS:
            problems.add(f"<{tag}> elements are not allowed")
        if tag == "style" and _EXTERNAL_CSS.search(element.text or ""):
            problems.add("styles may not import or reference other files")
        for name, value in element.attrib.items():
            attribute = _local(name)
            if attribute.startswith("on"):
                problems.add(f"event handlers ({attribute}) are not allowed")
            elif attribute == "href" and not value.strip().startswith("#"):
                problems.add("references to other files or sites are not allowed")
            elif attribute == "style" and _EXTERNAL_CSS.search(value):
                problems.add("styles may not import or reference other files")
    return sorted(problems)


def file_problems(name: str, data: bytes) -> list[str]:
    """Why a file cannot be part of a widget package, on its own (empty if it can).

    Whether the definition uses it well (parts, sizes) is checked when the
    package is built.
    """
    if not NAME_PATTERN.match(name):
        return [f"{name!r}: file names use letters, digits, '.', '_' and '-', up to 128 characters"]
    if content_type(name) is None:
        allowed = ", ".join(sorted(CONTENT_TYPES))
        return [f"{name!r}: only these kinds of files can be used: {allowed}"]
    if len(data) > (limit := size_limit(name)):
        return [f"{name!r} is larger than {limit // 1024} KiB"]
    kind = suffix(name)
    if kind == ".svg":
        return [f"{name}: {problem}" for problem in svg_problems(data)]
    if kind == ".glb":
        try:  # which parts it should have is the definition's business
            check_model(data, [f"part-{i}" for i in range(MAX_PARTS)])
        except MeshError as error:
            return [f"{name}: {error}"]
        return []
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return [f"{name!r} is not UTF-8 text"]
    return []
