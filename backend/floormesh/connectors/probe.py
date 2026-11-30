"""Trying a connector's connection before saving it (DC3): what connecting takes,
without starting the instance or touching its entities.

A type tries what it knows (`Connector.probe`); a config with an MQTT `broker` is
tried by connecting to it, as a client of its own, so that the running instance is
not thrown off the broker by a client with its id.
"""

import asyncio
import secrets
from datetime import datetime
from typing import Any, Final

from floormesh.connectors.base import Connector, ConnectorContext
from floormesh.connectors.mqtt import BrokerConfig, client
from floormesh.core.model import ContractModel

TIMEOUT: Final = 10.0


class ServerCertificate(ContractModel):
    """A server's certificate a connection stopped at, not trusted yet: what an
    administrator needs to accept it (an OPC UA server's, ADR-0054)."""

    sha256: str
    sha1: str
    subject: str
    not_after: datetime


class ConnectorProbe(ContractModel):
    """What trying the connection said."""

    ok: bool
    message: str
    certificate: ServerCertificate | None = None
    """The server's certificate, when the connection stopped because it is not trusted."""


async def probe(
    connector_type: type[Connector[Any]], config: Any, context: ConnectorContext | None = None
) -> ConnectorProbe:
    try:
        async with asyncio.timeout(TIMEOUT):
            reached = await connector_type.probe(config, context)
            broker = getattr(config, "broker", None)
            if reached is None and isinstance(broker, BrokerConfig):
                reached = await probe_broker(broker)
    except TimeoutError:
        return ConnectorProbe(ok=False, message=f"no answer within {TIMEOUT:g} s")
    except Exception as error:
        certificate = getattr(error, "certificate", None)
        return ConnectorProbe(
            ok=False,
            message=_why(error),
            certificate=certificate if isinstance(certificate, ServerCertificate) else None,
        )
    return ConnectorProbe(ok=True, message=reached or "nothing to connect to")


async def probe_broker(broker: BrokerConfig) -> str:
    """Connect to the broker and leave: raise when it cannot be done."""
    own = broker.model_copy(update={"client_id": f"floormesh-probe-{secrets.token_hex(4)}"})
    async with client(own, "probe"):
        pass
    return f"connected to the MQTT broker {broker.host}:{broker.port}"


def _why(error: BaseException) -> str:
    text = str(error) or "no details"
    return f"{type(error).__name__}: {text}"
