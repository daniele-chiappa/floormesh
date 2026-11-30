"""The registry of people (ADR-0041): the least FloorMesh keeps to name people and to
plan with them. The personnel system stays the reference; FloorMesh takes from it a
name, a badge, a department, whether someone works here now, and a few attributes."""

import uuid
from typing import Annotated, Final

from pydantic import Field, StringConstraints

from floormesh.core.model import ContractModel
from floormesh.core.types import UtcDatetime

MAX_ATTRIBUTES: Final = 20
MAX_LISTED: Final = 1000
MAX_PROBLEMS: Final = 200
"""Problems an import tells, the first ones: the others are only counted."""

ExternalId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Badge = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Department = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
AttributeName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")]
AttributeValue = Annotated[str, StringConstraints(max_length=200)] | bool | int | float


class PersonWrite(ContractModel):
    """A person as written: created, changed, or upserted by `external_id`."""

    display_name: DisplayName
    external_id: ExternalId | None = None
    """The personnel system's id, unique in the registry: imports and upserts find people
    by it."""

    badge: Badge | None = None
    """What the site's badge readers read, unique in the registry. It links the person to
    the tracked entity of kind `person` with the same `badge` attribute."""

    department: Department | None = None
    active: bool = True
    """Works here now. Inactive people stay for the plans that named them."""

    attributes: dict[AttributeName, AttributeValue] = Field(
        default_factory=dict, max_length=MAX_ATTRIBUTES
    )
    """A few free values (a role, a skill): nothing the registry has no use for."""


class Person(PersonWrite):
    """A person of the registry, as those with `people:manage` read it."""

    id: uuid.UUID
    revision: int
    created_at: UtcDatetime
    updated_at: UtcDatetime
    entity: str | None = None
    """The live entity of kind `person` with this badge, when one is tracked now."""


class PeoplePage(ContractModel):
    people: tuple[Person, ...]
    total: int
    """How many people match, these and the others."""


class ImportProblem(ContractModel):
    line: int
    """The file's line, from 1 (the header's)."""

    external_id: str | None = None
    message: str


class PeopleImport(ContractModel):
    """What an import of a CSV file did, or would do (`dry_run`)."""

    dry_run: bool
    created: int
    updated: int
    unchanged: int
    deactivated: int
    """People of the personnel system the file no longer lists, when asked to."""

    rejected: int
    """Lines not applied: `problems` tells why, for the first ones."""

    problems: tuple[ImportProblem, ...]
    ignored_columns: tuple[str, ...]
    """Columns the registry does not keep, left out."""
