"""Every issue a check finds says a phrase (ADR-0074): read from the checks' source."""

import ast
from pathlib import Path

import floormesh.mapping.checks
import floormesh.views.maps
from floormesh.mapping.check_phrases import CHECKS

SOURCES = [Path(m.__file__ or "") for m in (floormesh.mapping.checks, floormesh.views.maps)]

OWN_WORDS = {"build-error", "build-warning", "vertical-floor-missing"}
"""Issues in the build's own words: its error, its warnings and the reason stairs, a ramp or
an elevator reach no floor (`unreached`), whose phrases the build keeps when it has them."""


def calls(path: Path) -> list[ast.Call]:
    return [node for node in ast.walk(ast.parse(path.read_text())) if isinstance(node, ast.Call)]


def keys_of(node: ast.expr) -> list[str]:
    """The keys an argument gives: a text, or one of two."""
    if isinstance(node, ast.IfExp):
        return keys_of(node.body) + keys_of(node.orelse)
    return [node.value] if isinstance(node, ast.Constant) and isinstance(node.value, str) else []


def test_issues_are_made_from_what_the_checks_phrasebook_says() -> None:
    plain = []
    for path in SOURCES:
        for call in calls(path):
            if not (isinstance(call.func, ast.Name) and call.func.id == "Issue"):
                continue
            code = next((k.value for k in call.keywords if k.arg == "code"), None)
            if not (isinstance(code, ast.Constant) and code.value in OWN_WORDS):
                plain.append(f"{path.name}:{call.lineno}")
    assert plain == []  # each goes through Issue.said(CHECKS.say(...), ...)


def test_the_checks_say_the_keys_of_their_phrasebook_with_their_values() -> None:
    said: set[str] = set()
    wrong = []
    for path in SOURCES:
        said |= {
            node.value
            for node in ast.walk(ast.parse(path.read_text()))
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value.startswith("check.")
        }
        for call in calls(path):
            func = call.func
            if not (isinstance(func, ast.Attribute) and func.attr == "say" and call.args):
                continue
            if not (isinstance(func.value, ast.Name) and func.value.id == "CHECKS"):
                continue
            given = {k.arg for k in call.keywords}
            for key in keys_of(call.args[0]):
                if key not in CHECKS or (None not in given and given != CHECKS.names(key)):
                    wrong.append(f"{path.name}:{call.lineno} {key}")
    assert wrong == []
    assert sorted(said - set(CHECKS.english)) == []  # a key the phrasebook has not
    assert sorted(set(CHECKS.english) - said) == []  # a phrase no check says
