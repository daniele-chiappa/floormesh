"""FloorMesh's certificate as an OPC UA application over HTTP (ADR-0054): read by anyone
signed in, renewed with `connectors:manage`."""

from pydantic import SecretStr

from floormesh.connectors.opcua.certificates import thumbprint
from tests.api.conftest import AppFactory

URL = "/api/connectors/opcua/certificate"


async def test_the_certificate_is_made_once_and_renewed_by_managers(
    running_app: AppFactory,
) -> None:
    async with running_app(secret_key=SecretStr("the tests' secret key, long enough")) as api:
        assert (await api.get(URL)).status_code == 401
        await api.login("viewer")
        info = (await api.get(URL)).json()
        assert info["kept"] is True
        assert info["application_uri"].startswith("urn:floormesh:")
        assert (await api.get(URL)).json() == info
        der = await api.get(f"{URL}.der")
        assert der.headers["content-type"] == "application/pkix-cert"
        assert "floormesh-opcua.der" in der.headers["content-disposition"]
        assert thumbprint(der.content) == info["sha256"]

        assert (await api.post(f"{URL}/renew")).status_code == 403
        await api.as_user("admin")
        renewed = await api.post(f"{URL}/renew")
        assert renewed.status_code == 200, renewed.text
        assert renewed.json()["sha256"] != info["sha256"]
        assert (await api.get(URL)).json() == renewed.json()


async def test_without_a_secret_key_it_is_made_for_this_start(running_app: AppFactory) -> None:
    async with running_app() as api:
        await api.login("viewer")
        assert (await api.get(URL)).json()["kept"] is False
