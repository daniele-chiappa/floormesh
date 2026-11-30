"""YAML for configuration files, with YAML 1.2 booleans.

PyYAML follows YAML 1.1, where unquoted `on`, `off`, `yes` and `no` are
booleans: a widget's `on: zone.entered` would become `{True: "zone.entered"}`.
Here only `true` and `false` are booleans; everything else stays a string.
Loading is always safe (no arbitrary Python objects).
"""

import re
from typing import Any

import yaml

_BOOL = "tag:yaml.org,2002:bool"


class _Loader(yaml.SafeLoader):
    pass


_Loader.yaml_implicit_resolvers = {
    first: [(tag, pattern) for tag, pattern in resolvers if tag != _BOOL]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(
    _BOOL, re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")
)


def load_yaml(text: str | bytes) -> Any:
    return yaml.load(text, Loader=_Loader)  # noqa: S506 - _Loader is a SafeLoader
