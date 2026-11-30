"""Environment variables in connector configuration: `${NAME}` and `${NAME:-default}`.

Substitution happens after YAML parsing, in string values only, so a value can
never change the structure of the file. `$$` stands for a literal `$`. A
variable that is not set and has no default is an error, and every missing
variable is reported at once. A string that is exactly one reference keeps
the variable's text, which the connector's config model then converts (for
example `port: ${MQTT_PORT:-1883}` becomes the number 1883).
"""

import re
from collections.abc import Mapping
from typing import Any

_REFERENCE = re.compile(r"\$\$|\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


class MissingVariablesError(ValueError):
    def __init__(self, names: list[str]) -> None:
        super().__init__(f"environment variable(s) not set: {', '.join(names)}")
        self.names = names


def substitute(data: Any, environ: Mapping[str, str]) -> Any:
    """`data` with every `${NAME}` in its strings replaced from `environ`."""
    missing: set[str] = set()
    result = _walk(data, environ, missing)
    if missing:
        raise MissingVariablesError(sorted(missing))
    return result


def _walk(data: Any, environ: Mapping[str, str], missing: set[str]) -> Any:
    if isinstance(data, str):
        return _string(data, environ, missing)
    if isinstance(data, dict):
        return {key: _walk(value, environ, missing) for key, value in data.items()}
    if isinstance(data, list):
        return [_walk(value, environ, missing) for value in data]
    return data


def _string(text: str, environ: Mapping[str, str], missing: set[str]) -> str:
    def replace(match: re.Match[str]) -> str:
        if match[0] == "$$":
            return "$"
        name, default = match[1], match[2]
        if name in environ:
            return environ[name]
        if default is not None:
            return default
        missing.add(name)
        return ""

    return _REFERENCE.sub(replace, text)
