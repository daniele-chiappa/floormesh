"""An `opcua` instance's config (ADR-0054): what goes together, what is refused."""

from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.connectors.opcua.config import OpcUaConfig


def test_the_config_says_what_goes_together() -> None:
    def refused(**fields: Any) -> str:
        with pytest.raises(ValidationError) as caught:
            OpcUaConfig.model_validate({"endpoint": "opc.tcp://plc:4840", **fields})
        return str(caught.value)

    assert "opc.tcp://host:port/path" in refused(endpoint="http://plc:4840")
    assert "no user in the endpoint" in refused(endpoint="opc.tcp://me:pw@plc:4840")
    assert "`policy` needs" in refused(security="none", policy="Basic256Sha256")
    assert "go together" in refused(username="operator")
    assert "not both" in refused(
        username="u", password="env:P", user_certificate_file="/c", user_key_file="/k"
    )
    assert "64 hexadecimal digits" in refused(trusted=["AB:CD"])
    assert "Basic256" in refused(policy="Basic256")  # deprecated: not among the choices
    written = "sha256:" + "ab" * 32
    cfg = OpcUaConfig.model_validate({"endpoint": "opc.tcp://plc:4840", "trusted": [written]})
    assert cfg.trusted == (":".join(["AB"] * 32),)
    assert cfg.security == "sign_and_encrypt"


def test_devices_and_their_nodes() -> None:
    def refused(device: dict[str, Any], **fields: Any) -> str:
        with pytest.raises(ValidationError) as caught:
            OpcUaConfig.model_validate(
                {"endpoint": "opc.tcp://plc:4840", "devices": [device], **fields}
            )
        return str(caught.value)

    def node(**fields: Any) -> dict[str, Any]:
        return {"id": "P", "nodes": [{"attribute": "a", **fields}]}

    assert "one of them" in refused(node())
    assert "one of them" in refused(node(node="i=1", path="A"))
    assert "is not a NodeId" in refused(node(node="Press.Count"))
    assert "is not a NodeId" in refused({"id": "P", "root": "x", "status": {"path": "S"}})
    assert "other than 0" in refused(node(path="A", scale=0))
    assert "not both" in refused(node(path="A", scale=2, values={0: "off"}))
    assert "reads nothing" in refused({"id": "P"})
    twice = {"id": "P", "nodes": [{"attribute": "a", "path": "A"}, {"attribute": "a", "path": "B"}]}
    assert "attributes read twice" in refused(twice)
    assert "must be unique" in refused(node(path="A"), devices=[node(path="A"), node(path="B")])
    assert "100 ms at least" in refused(node(path="A"), publishing="50ms")
    assert "a second at least" in refused(node(path="A"), every="500ms")

    cfg = OpcUaConfig.model_validate(
        {
            "endpoint": "opc.tcp://plc:4840",
            "devices": [
                {
                    "id": "P",
                    "root": " nsu=urn:maker:plc;s=Line1.Press1 ",
                    "nodes": [{"attribute": "state", "path": "State", "values": {0: "idle"}}],
                    "status": {"path": "On", "values": {True: "running", False: "off"}},
                }
            ],
        }
    )
    device = cfg.devices[0]
    assert device.kind == "machine"
    assert device.root == "nsu=urn:maker:plc;s=Line1.Press1"
    assert device.nodes[0].values == {"0": "idle"}  # looked up as text
    assert device.status is not None
    assert device.status.values == {"true": "running", "false": "off"}
