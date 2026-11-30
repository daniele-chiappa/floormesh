"""FloorMesh's guides, served by the instance: the web client's `/help` shows them, and the
«?» of its pages open their sections. They are the guides of the version installed, and
need no Internet, as in a plant: `docs/` of the repository (`FLOORMESH_DOCS_DIR`, the
image's `/opt/floormesh/docs`), the guides and the decisions (`adr/`), in English, as
Markdown, which the client renders. For whoever signed in, as the rest of the interface.
"""

from pathlib import Path
from typing import Final, Literal

from fastapi import APIRouter, HTTPException, status

from floormesh.api.deps import RuntimeDep, UserDep
from floormesh.core.model import ContractModel

router = APIRouter(prefix="/api/help", tags=["help"])

DECISIONS: Final = "adr"
"""The folder of the decisions, inside the guides'."""

TEMPLATE: Final = "0000-template"
"""The decisions' template, for whoever writes one: no decision."""

Kind = Literal["guide", "decision"]


class HelpGuide(ContractModel):
    name: str
    """What the client's address says: `views`, `adr/0074-the-interface-in-more-languages`."""
    title: str
    """The guide's first heading."""
    kind: Kind


class HelpGuides(ContractModel):
    guides: list[HelpGuide]
    """The guides, then the decisions, each by name; none where the instance has no
    guides (`FLOORMESH_DOCS_DIR` unset)."""


class HelpPage(HelpGuide):
    markdown: str


def _found(docs: Path | None) -> dict[str, tuple[Path, Kind]]:
    """The guides by name, from the folder's listing: a name asked for is one of these, so
    nothing outside the folder can be read."""
    if docs is None or not docs.is_dir():
        return {}
    found: dict[str, tuple[Path, Kind]] = {}
    for path in sorted(docs.glob("*.md")):
        if path.is_file():
            found[path.stem] = (path, "guide")
    for path in sorted((docs / DECISIONS).glob("*.md")):
        if path.is_file() and path.stem != TEMPLATE:
            found[f"{DECISIONS}/{path.stem}"] = (path, "decision")
    return found


def _title(path: Path, name: str) -> str:
    """The first `# ` heading; the name without one."""
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            if line.startswith("# "):
                return line[2:].strip()
    return name


@router.get("", response_model=HelpGuides)
async def guides(_: UserDep, runtime: RuntimeDep) -> HelpGuides:
    found = _found(runtime.settings.docs_dir)
    return HelpGuides(
        guides=[
            HelpGuide(name=name, title=_title(path, name), kind=kind)
            for name, (path, kind) in found.items()
        ]
    )


@router.get("/{name:path}", response_model=HelpPage)
async def guide(name: str, _: UserDep, runtime: RuntimeDep) -> HelpPage:
    found = _found(runtime.settings.docs_dir).get(name)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no guide {name}")
    path, kind = found
    return HelpPage(
        name=name,
        title=_title(path, name),
        kind=kind,
        markdown=path.read_text(encoding="utf-8"),
    )
