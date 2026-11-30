"""The editing vectors of `contracts/editing/`, which the editor's engine passes too."""

import json
from pathlib import Path
from typing import Any

VECTORS = Path(__file__).resolve().parents[3] / "contracts" / "editing"


def vectors(name: str) -> Any:
    return json.loads((VECTORS / f"{name}.json").read_text(encoding="utf-8"))


def close(actual: Any, expected: Any, path: str = "") -> None:
    """Equal, numbers within a micrometre (criterion 6: the two languages' floats)."""
    if isinstance(expected, int | float) and not isinstance(expected, bool):
        assert isinstance(actual, int | float), f"{path}: {actual!r} is no number"
        assert abs(actual - expected) <= 1e-6, f"{path}: {actual} != {expected}"
    elif isinstance(expected, dict):
        assert isinstance(actual, dict), f"{path}: {actual!r} is no object"
        assert actual.keys() == expected.keys(), f"{path}: {sorted(actual)} != {sorted(expected)}"
        for key, value in expected.items():
            close(actual[key], value, f"{path}.{key}")
    elif isinstance(expected, list | tuple):
        assert isinstance(actual, list | tuple), f"{path}: {actual!r} is no list"
        assert len(actual) == len(expected), f"{path}: {len(actual)} != {len(expected)} items"
        for i, (a, e) in enumerate(zip(actual, expected, strict=True)):
            close(a, e, f"{path}[{i}]")
    else:
        assert actual == expected, f"{path}: {actual!r} != {expected!r}"
