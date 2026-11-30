"""`log` connector: writes selected bus events to the application log.

Handy to watch what the bus carries during development, and the smallest
example of an outbound connector.
"""

from floormesh.connectors.base import OutboundConfig, OutboundConnector
from floormesh.core.events import BaseEvent


class LogConfig(OutboundConfig):
    pass


class LogConnector(OutboundConnector[LogConfig]):
    config_model = LogConfig

    async def handle(self, event: BaseEvent) -> None:
        self.log.info(event.type, payload=event.model_dump(mode="json"))
