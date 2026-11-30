"""Connector types, discovered through the `floormesh.connectors` entry point group.

Third-party packages add connector types by declaring, in their `pyproject.toml`:

    [project.entry-points."floormesh.connectors"]
    my-connector = "my_package.module:MyConnector"

A plugin that fails to import is reported, not fatal: the other types still load.
"""

from importlib.metadata import entry_points
from typing import Any, Final

import structlog

from floormesh.connectors.base import Connector
from floormesh.core.model import ContractModel

log = structlog.get_logger(__name__)

ENTRY_POINT_GROUP: Final = "floormesh.connectors"


class UnknownConnectorTypeError(LookupError):
    pass


class ConnectorTypeInfo(ContractModel):
    """A connector type and the JSON Schema of its config (for generated forms)."""

    type: str
    direction: str
    config_schema: dict[str, Any]


class ConnectorRegistry:
    def __init__(self) -> None:
        self._types: dict[str, type[Connector[Any]]] = {}
        self.broken: dict[str, str] = {}
        """Entry points that failed to load, with the error."""

    @classmethod
    def discover(cls) -> "ConnectorRegistry":
        registry = cls()
        for entry_point in entry_points(group=ENTRY_POINT_GROUP):
            try:
                connector_type = entry_point.load()
            except Exception as error:
                log.exception("connector plugin failed to load", plugin=entry_point.name)
                registry.broken[entry_point.name] = f"{type(error).__name__}: {error}"
                continue
            registry.register(entry_point.name, connector_type)
        return registry

    def register(self, name: str, connector_type: type[Connector[Any]]) -> None:
        if not (isinstance(connector_type, type) and issubclass(connector_type, Connector)):
            raise TypeError(f"connector type {name!r} must be a Connector subclass")
        if name in self._types and self._types[name] is not connector_type:
            raise ValueError(f"connector type {name!r} is already registered")
        self._types[name] = connector_type

    def get(self, name: str) -> type[Connector[Any]]:
        if name in self._types:
            return self._types[name]
        if name in self.broken:
            raise UnknownConnectorTypeError(
                f"connector type {name!r} failed to load: {self.broken[name]}"
            )
        available = ", ".join(sorted(self._types)) or "none"
        raise UnknownConnectorTypeError(f"unknown connector type {name!r}; available: {available}")

    @property
    def names(self) -> list[str]:
        return sorted(self._types)

    def describe(self) -> list[ConnectorTypeInfo]:
        return [
            ConnectorTypeInfo(
                type=name,
                direction=self._types[name].direction,
                config_schema=self._types[name].config_model.model_json_schema(),
            )
            for name in self.names
        ]
