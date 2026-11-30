"""What the API says of Asset Administration Shells (ADR-0049)."""

from datetime import datetime
from typing import Any

from floormesh.core.model import ContractModel


class SubmodelSummary(ContractModel):
    id: str
    id_short: str | None
    semantic_id: str | None
    """The first key of its semantic id: which template it follows."""


class ShellFileInfo(ContractModel):
    path: str
    content_type: str
    size: int


class ShellSummary(ContractModel):
    id: str
    id_short: str | None
    global_asset_id: str | None
    source: str
    """`upload`, or `connector:<id>`."""

    submodels: tuple[SubmodelSummary, ...]
    files: tuple[ShellFileInfo, ...]
    entities: tuple[str, ...]
    """The entities whose `asset_id` is its asset's, now."""

    updated_at: datetime


class EntityShell(ContractModel):
    """An entity's shell, for its window: the shell and its submodels as AAS JSON."""

    id: str
    id_short: str | None
    global_asset_id: str | None
    source: str
    environment: dict[str, Any]
    files: tuple[ShellFileInfo, ...]
    updated_at: datetime


class ShellImport(ContractModel):
    shells: tuple[ShellSummary, ...]
