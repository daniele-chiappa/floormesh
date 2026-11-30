"""People from a CSV file (ADR-0041): read, checked line by line, and planned against the
registry. Applying the plan is the store's.

The file has a header. `external_id` and `display_name` (or `name`) are needed: an
import finds people by the personnel system's id. `badge`, `department` and `active` are
read when there, and `attributes.<name>` columns are attributes. Other columns are left
out and named in the report: an export of a personnel system carries more than the
registry keeps.

A line sets what its columns say and leaves the rest of the person as it is: an empty
cell clears a badge, a department or an attribute; an empty `active` is `true`. Commas,
semicolons or tabs separate the values (the header's most frequent); the file is UTF-8,
with or without a byte order mark, else Windows-1252, as spreadsheets save it.
"""

import csv
import io
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Final

from pydantic import ValidationError

from floormesh.connectors.definitions import describe
from floormesh.people.models import ImportProblem, Person, PersonWrite

MAX_BYTES: Final = 5 * 1024 * 1024
MAX_ROWS: Final = 20_000
NEEDED: Final = ("external_id", "display_name")
COLUMNS: Final = (*NEEDED, "badge", "department", "active")
ALIASES: Final = {"name": "display_name"}
ATTRIBUTE: Final = "attributes."
WRITTEN: Final[set[str]] = set(PersonWrite.model_fields)
YES: Final = frozenset({"", "true", "yes", "y", "1"})
NO: Final = frozenset({"false", "no", "n", "0"})


@dataclass(frozen=True, slots=True)
class Row:
    line: int
    external_id: str
    values: dict[str, str]
    """The registry's columns the file has (but `external_id`), as written."""

    attributes: dict[str, str]
    """By name: an empty value removes the attribute."""


@dataclass(slots=True)
class ReadFile:
    rows: list[Row] = field(default_factory=list)
    problems: list[ImportProblem] = field(default_factory=list)
    """Lines that could not be read: they are not applied."""

    listed: set[str] = field(default_factory=set)
    """Every `external_id` of the file, of lines read or not."""

    ignored: tuple[str, ...] = ()
    unreadable: str | None = None
    """Why the file as a whole could not be read: nothing of it is applied."""


@dataclass(slots=True)
class Plan:
    creates: list[PersonWrite] = field(default_factory=list)
    updates: list[tuple[Person, PersonWrite]] = field(default_factory=list)
    deactivations: list[Person] = field(default_factory=list)
    unchanged: int = 0
    problems: list[ImportProblem] = field(default_factory=list)

    @property
    def changes(self) -> int:
        return len(self.creates) + len(self.updates) + len(self.deactivations)


def read_csv(data: bytes) -> ReadFile:
    text = _decoded(data)
    first = text.split("\n", 1)[0]
    delimiter = max((",", ";", "\t"), key=first.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    read = ReadFile()
    try:
        header = next(reader, None)
        if header is None:
            read.unreadable = "the file is empty"
            return read
        columns, ignored, unreadable = _columns(header)
        read.ignored = ignored
        if unreadable is not None:
            read.unreadable = unreadable
            return read
        records = 0
        for record in reader:
            if not any(cell.strip() for cell in record):
                continue
            records += 1
            if records > MAX_ROWS:
                read.unreadable = f"more than {MAX_ROWS:,} people: split the file"
                return read
            _read_record(read, reader.line_num, record, columns, len(header))
    except csv.Error as error:
        read.unreadable = f"line {reader.line_num}: {error}"
    return read


def _decoded(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _columns(header: list[str]) -> tuple[list[str | None], tuple[str, ...], str | None]:
    """Each position's column (`None`: left out), the columns left out, and what makes
    the header unusable."""
    columns: list[str | None] = []
    ignored: list[str] = []
    for written in header:
        name = written.strip()
        if name.lower().startswith(ATTRIBUTE):
            attribute = name[len(ATTRIBUTE) :].strip()
            column: str | None = ATTRIBUTE + attribute if _attribute_name(attribute) else None
        else:
            key = name.lower().replace(" ", "_").replace("-", "_")
            key = ALIASES.get(key, key)
            column = key if key in COLUMNS else None
        if column is None:
            ignored.append(name)
        elif column in columns:
            return [], (), f"the column {column} is there twice"
        columns.append(column)
    if missing := [c for c in NEEDED if c not in columns]:
        return [], (), f"the file needs the columns {' and '.join(missing)}"
    return columns, tuple(ignored), None


def _attribute_name(name: str) -> bool:
    try:
        PersonWrite.model_validate({"display_name": "x", "attributes": {name: ""}})
    except ValidationError:
        return False
    return True


def _read_record(
    read: ReadFile, line: int, record: list[str], columns: list[str | None], width: int
) -> None:
    cells = {column: record[i].strip() for i, column in enumerate(columns[: len(record)]) if column}
    external_id = cells.pop("external_id", "")
    if external_id:
        read.listed.add(external_id)
    if len(record) != width:
        message = f"{len(record)} values, where the header has {width} columns"
        read.problems.append(
            ImportProblem(line=line, external_id=external_id or None, message=message)
        )
        return
    if not external_id:
        read.problems.append(ImportProblem(line=line, message="no external_id"))
        return
    attributes = {
        name[len(ATTRIBUTE) :]: cells.pop(name)
        for name in list(cells)
        if name.startswith(ATTRIBUTE)
    }
    read.rows.append(Row(line=line, external_id=external_id, values=cells, attributes=attributes))


def plan_import(read: ReadFile, people: Iterable[Person], *, deactivate_missing: bool) -> Plan:
    """What applying the file would do to the registry: people created and changed, those
    deactivated, and the lines that cannot be applied, with why."""
    plan = Plan()
    if read.unreadable is not None:
        plan.problems.append(ImportProblem(line=1, message=read.unreadable))
        return plan
    plan.problems.extend(read.problems)
    registry = list(people)
    by_external = {p.external_id: p for p in registry if p.external_id is not None}

    def reject(row: Row, message: str) -> None:
        plan.problems.append(
            ImportProblem(line=row.line, external_id=row.external_id, message=message)
        )

    lines: dict[str, list[int]] = defaultdict(list)
    for row in read.rows:
        lines[row.external_id].append(row.line)
    candidates: list[tuple[Row, Person | None, PersonWrite]] = []
    for row in read.rows:
        if len(seen := lines[row.external_id]) > 1:
            reject(row, f"its external_id is on lines {', '.join(map(str, seen))}")
            continue
        current = by_external.get(row.external_id)
        try:
            candidates.append((row, current, _merged(row, current)))
        except ValidationError as error:  # before ValueError, which it is too
            reject(row, "; ".join(describe(error)))
        except ValueError as error:
            reject(row, str(error))

    for row, message in _badge_clashes(candidates, registry):
        reject(row, message)
    rejected = {problem.line for problem in plan.problems}
    for row, current, write in candidates:
        if row.line in rejected:
            continue
        if current is None:
            plan.creates.append(write)
        elif written(current) == write:
            plan.unchanged += 1
        else:
            plan.updates.append((current, write))
    if deactivate_missing:
        plan.deactivations = [
            p
            for p in registry
            if p.active and p.external_id is not None and p.external_id not in read.listed
        ]
    plan.problems.sort(key=lambda problem: problem.line)
    return plan


def written(person: Person) -> PersonWrite:
    """What was written of a person: what an import or an upsert compares."""
    return PersonWrite.model_validate(person.model_dump(include=WRITTEN))


def _merged(row: Row, current: Person | None) -> PersonWrite:
    fields: dict[str, Any] = current.model_dump(include=WRITTEN) if current is not None else {}
    fields["external_id"] = row.external_id
    for name, value in row.values.items():
        if name == "active":
            fields["active"] = _flag(value)
        elif name == "display_name" and not value:
            raise ValueError("no display_name")
        else:
            fields[name] = value or None
    attributes = dict(fields.get("attributes") or {})
    for name, value in row.attributes.items():
        if value:
            attributes[name] = value
        else:
            attributes.pop(name, None)
    fields["attributes"] = attributes
    return PersonWrite.model_validate(fields)


def _flag(value: str) -> bool:
    if value.lower() in YES:
        return True
    if value.lower() in NO:
        return False
    raise ValueError(f"active is {value!r}: write true or false")


def _badge_clashes(
    candidates: list[tuple[Row, Person | None, PersonWrite]], registry: list[Person]
) -> list[tuple[Row, str]]:
    """Lines giving someone a badge that someone else would still have: the badges people
    hold after the import, the lines rejected and the people they name kept as they are,
    until no badge is held twice."""
    clashes: list[tuple[Row, str]] = []
    left = list(candidates)
    while True:
        touched = {current.id for _, current, _ in left if current is not None}
        holders: dict[str, list[tuple[Row | None, Person | None]]] = defaultdict(list)
        for person in registry:
            if person.badge is not None and person.id not in touched:
                holders[person.badge].append((None, person))
        for row, current, write in left:
            if write.badge is not None:
                holders[write.badge].append((row, current))
        found: dict[int, str] = {}
        for badge, held in holders.items():
            if len(held) < 2:
                continue
            for bringing, current in held:
                if bringing is None or (current is not None and current.badge == badge):
                    continue  # who has it now keeps it
                found[bringing.line] = _clash(badge, bringing, held)
        if not found:
            return clashes
        clashes.extend((row, found[row.line]) for row, _, _ in left if row.line in found)
        left = [c for c in left if c[0].line not in found]


def _clash(badge: str, row: Row, held: list[tuple[Row | None, Person | None]]) -> str:
    for other, person in held:
        if other is not None and other.line != row.line:
            return f"badge {badge!r} is on line {other.line} too"
        if other is None and person is not None:
            return f"badge {badge!r} is {person.display_name}'s ({person.external_id or person.id})"
    return f"badge {badge!r} is someone else's"
