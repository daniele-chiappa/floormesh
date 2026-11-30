"""Elements of the drawings converted, and paths moved sideways, as the editor does."""

from typing import Any

import pytest
from pydantic import TypeAdapter

from floormesh.editing.convert import convert_to
from floormesh.editing.geometry import fixed, js_round, offset_path
from floormesh.mapping.primitives import Primitive
from tests.editing.vectors import close, vectors

PRIMITIVE: TypeAdapter[Primitive] = TypeAdapter(Primitive)


@pytest.mark.parametrize("case", vectors("offset")["cases"], ids=lambda c: c["about"])
def test_a_path_moved_sideways(case: dict[str, Any]) -> None:
    points = [tuple(p) for p in case["points"]]
    close(offset_path(points, case["distance"], case["closed"]), case["moved"])


@pytest.mark.parametrize(
    "case",
    vectors("convert")["cases"],
    ids=lambda c: f"{c['primitive']['id']}-{c['target']}-{c['options'].get('side', '')}",
)
def test_an_element_converted(case: dict[str, Any]) -> None:
    primitive = PRIMITIVE.validate_python(case["primitive"])
    close(convert_to(primitive, case["target"], **case["options"]), case["feature"])


def test_rounding_as_javascript_does() -> None:
    assert [js_round(v) for v in (2.5, -2.5, 0.49999999999999994, -0.5)] == [3, -2, 0, 0]
    assert fixed(-0.00001, 4) == 0.0
    assert str(fixed(-0.00001, 4)) == "0.0"  # never -0
