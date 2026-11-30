"""People from a CSV file (ADR-0041): its lines read and checked, and what applying them
would do to the registry."""

import uuid
from datetime import UTC, datetime

from floormesh.people.imports import Plan, plan_import, read_csv
from floormesh.people.models import Person

T0 = datetime(2026, 10, 4, 8, tzinfo=UTC)


def person(
    external_id: str | None, name: str, badge: str | None = None, **fields: object
) -> Person:
    return Person.model_validate(
        {"id": uuid.uuid4(), "external_id": external_id, "display_name": name, "badge": badge,
         "revision": 1, "created_at": T0, "updated_at": T0, **fields}
    )  # fmt: skip


def plan(text: str, *registry: Person, deactivate_missing: bool = False) -> Plan:
    return plan_import(read_csv(text.encode()), registry, deactivate_missing=deactivate_missing)


def test_a_file_s_people_are_created_or_changed_by_their_external_id() -> None:
    ada = person("E1", "Ada", "B-1", department="Assembly", attributes={"role": "lead"})
    bob = person("E2", "Bob", "B-2")
    done = plan(
        "external_id,name,badge,department,attributes.role\n"
        "E1,Ada Lovelace,B-1,Assembly,lead\n"  # a new name
        "E2,Bob,B-2,,\n"  # nothing new: no department, no role
        "E3,Cy,B-3,Machining,operator\n",
        ada,
        bob,
    )
    assert done.problems == []
    [(was, ada_now)] = done.updates
    assert (was.id, ada_now.display_name, ada_now.attributes) == (
        ada.id,
        "Ada Lovelace",
        {"role": "lead"},
    )
    assert done.unchanged == 1
    [cy] = done.creates
    assert (cy.external_id, cy.badge, cy.department, cy.active) == ("E3", "B-3", "Machining", True)
    assert cy.attributes == {"role": "operator"}


def test_columns_left_out_change_nothing_and_empty_cells_clear() -> None:
    ada = person(
        "E1", "Ada", "B-1", department="Assembly", attributes={"role": "lead", "shift": "A"}
    )
    done = plan("external_id;display_name;attributes.role;active\nE1;Ada;;no\n", ada)
    [(_, ada_now)] = done.updates
    assert ada_now.badge == "B-1"  # no badge column: kept
    assert ada_now.department == "Assembly"
    assert ada_now.attributes == {"shift": "A"}  # an empty cell removes the attribute
    assert ada_now.active is False


def test_other_columns_are_left_out_and_named() -> None:
    read = read_csv(
        "﻿External ID\tDisplay Name\tBirth date\tIBAN\tattributes.bad name\n"
        "E1\tAda\t1815-12-10\tIT00X\tx\n".encode()
    )
    assert read.ignored == ("Birth date", "IBAN", "attributes.bad name")
    [row] = read.rows
    assert (row.external_id, row.values, row.attributes) == ("E1", {"display_name": "Ada"}, {})


def test_a_spreadsheet_s_windows_1252_is_read_too() -> None:
    read = read_csv("external_id;display_name\nE1;Tomás García\n".encode("cp1252"))
    assert read.rows[0].values == {"display_name": "Tomás García"}


def test_lines_with_problems_are_told_and_the_others_applied() -> None:
    done = plan(
        "external_id,display_name,badge,active\n"
        "E1,Ada,B-1,true\n"
        ",Nobody,B-9,\n"  # line 3
        "E2,,B-2,\n"  # line 4
        "E3,Cy,B-3,perhaps\n"  # line 5
        "E4,Di,B-4\n"  # line 6: a value short
        "E5,Ed,B-5,true\n"
        "E5,Ed again,B-6,true\n"  # line 8
        "E6,Fay," + "x" * 65 + ",\n"  # line 9
        "\n"
        "E7,Gus,,\n",  # line 11: no badge is fine
    )
    assert [(p.line, p.external_id, p.message) for p in done.problems] == [
        (3, None, "no external_id"),
        (4, "E2", "no display_name"),
        (5, "E3", "active is 'perhaps': write true or false"),
        (6, "E4", "3 values, where the header has 4 columns"),
        (7, "E5", "its external_id is on lines 7, 8"),
        (8, "E5", "its external_id is on lines 7, 8"),
        (9, "E6", "badge: String should have at most 64 characters"),
    ]
    assert [p.external_id for p in done.creates] == ["E1", "E7"]


def test_a_file_without_the_needed_columns_is_not_read() -> None:
    done = plan("id,name\n1,Ada\n", deactivate_missing=True)
    assert [(p.line, p.message) for p in done.problems] == [
        (1, "the file needs the columns external_id")
    ]
    assert done.changes == 0
    twice = plan("external_id,display_name,name\nE1,Ada,Ada\n")
    assert twice.problems[0].message == "the column display_name is there twice"


def test_a_badge_is_held_by_one_person_only() -> None:
    ada = person("E1", "Ada", "B-1")
    bob = person("E2", "Bob", "B-2")
    eve = person(None, "Eve", "B-7")  # in the registry, not in the personnel system
    swapped = plan("external_id,display_name,badge\nE1,Ada,B-2\nE2,Bob,B-1\n", ada, bob)
    assert swapped.problems == []
    assert {w.external_id: w.badge for _, w in swapped.updates} == {"E1": "B-2", "E2": "B-1"}

    clashing = plan(
        "external_id,display_name,badge\n"
        "E1,Ada,B-7\n"  # Eve's
        "E3,Cy,B-8\n"
        "E4,Di,B-8\n"  # twice in the file
        "E2,Bob,B-1\n",  # Ada's, who keeps it since her line is not applied
        ada,
        bob,
        eve,
    )
    assert [(p.line, p.message) for p in clashing.problems] == [
        (2, f"badge 'B-7' is Eve's ({eve.id})"),
        (3, "badge 'B-8' is on line 4 too"),
        (4, "badge 'B-8' is on line 3 too"),
        (5, "badge 'B-1' is Ada's (E1)"),
    ]
    assert clashing.changes == 0


def test_people_the_file_no_longer_lists_may_be_deactivated() -> None:
    ada = person("E1", "Ada")
    bob = person("E2", "Bob")
    gone = person("E3", "Cy")
    left = person("E4", "Di", active=False)
    manual = person(None, "Eve")  # not the personnel system's
    text = "external_id,display_name,badge\nE1,Ada,\nE2,Bob,x" + "x" * 64 + "\n"
    kept = plan(text, ada, bob, gone, left, manual)
    assert kept.deactivations == []
    done = plan(text, ada, bob, gone, left, manual, deactivate_missing=True)
    # Bob's line is not applied, but he is listed: only Cy goes.
    assert [p.display_name for p in done.deactivations] == ["Cy"]
    assert done.unchanged == 1
