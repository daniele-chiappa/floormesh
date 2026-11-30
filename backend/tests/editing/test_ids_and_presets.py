"""Ids of new features and what shapes are drawn as, as the editor makes them."""

from typing import Any

import pytest

from floormesh.editing.ids import id_prefix, new_id
from floormesh.editing.presets import BY_ID, drawn_as, new_shape
from tests.editing.vectors import vectors


@pytest.mark.parametrize("case", vectors("ids")["prefixes"], ids=lambda c: c["layer"])
def test_a_layers_prefix(case: dict[str, Any]) -> None:
    assert id_prefix(case["layer"]) == case["prefix"]


@pytest.mark.parametrize("case", vectors("ids")["new_ids"], ids=lambda c: c["id"])
def test_a_new_id(case: dict[str, Any]) -> None:
    taken = (set(case["sketch"]), set(case["reserved"]), set(case["taken"]))
    assert new_id(case["prefix"], *taken) == case["id"]


@pytest.mark.parametrize("case", vectors("draw-as")["new"], ids=lambda c: c["preset"])
def test_a_new_shape(case: dict[str, Any]) -> None:
    assert new_shape(BY_ID[case["preset"]]) == case["properties"]


@pytest.mark.parametrize("case", vectors("draw-as")["drawn_as"], ids=lambda c: c["preset"])
def test_drawn_as_another_preset(case: dict[str, Any]) -> None:
    assert drawn_as(case["properties"], BY_ID[case["preset"]]) == case["drawn"]
