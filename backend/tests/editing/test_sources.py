"""A drawing's source written into a manifest, as the import assistant writes it."""

from typing import Any

import pytest

from floormesh.editing.sources import draws_every_layer, with_source
from tests.editing.vectors import close, vectors

SOURCES = vectors("sources")


@pytest.mark.parametrize("case", SOURCES["cases"], ids=lambda c: c["about"])
def test_a_source_written(case: dict[str, Any]) -> None:
    written = with_source(
        case["manifest"], SOURCES["site"], case["floor"], case["source"],
        case["draw_every_layer"], case["north"],
    )  # fmt: skip
    close(written, case["written"])


def test_whether_every_layer_is_drawn() -> None:
    assert draws_every_layer(None)
    assert not draws_every_layer({"layer_rules": [{"match": "^walls$"}]})
    assert draws_every_layer({"layer_rules": [{"match": ".*", "generator": "passthrough"}]})
