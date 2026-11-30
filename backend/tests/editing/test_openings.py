"""Doors, gates and windows kept on their walls (ADR-0062), as the editor keeps them."""

from typing import Any

import pytest

from floormesh.editing.openings import followed, hosted_by
from tests.editing.vectors import close, vectors


@pytest.mark.parametrize("case", vectors("openings")["cases"], ids=lambda c: c["about"])
def test_openings_follow_their_walls(case: dict[str, Any]) -> None:
    features = case["features"]
    by_id = {f["properties"]["id"]: f for f in features}
    before = {k: by_id[k] for k in case["after"]}
    after = {k: {**by_id[k], "geometry": g} for k, g in case["after"].items()}

    close(followed(features, before, after, frozenset(case["skip"])), case["moved"])
    assert hosted_by(features, list(case["after"])) == case["hosted"]
