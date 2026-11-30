"""AASX packages read safely (ADR-0049): shells, submodels, files; hostile zips refused."""

import pytest

from floormesh.aas.package import Limits, PackageError, read_package
from tests.aas.support import PDF, machine_package, with_part, with_type


def test_a_machine_s_shell_its_submodels_and_its_manual() -> None:
    [shell] = read_package(machine_package())

    assert (shell.id, shell.id_short, shell.global_asset_id) == (
        "urn:example:aas:press-1",
        "Press1",
        "urn:example:asset:press-1",
    )
    names = sorted(s["idShort"] for s in shell.environment["submodels"])
    assert names == ["Nameplate", "TechnicalData"]
    [aas] = shell.environment["assetAdministrationShells"]
    assert aas["assetInformation"]["globalAssetId"] == "urn:example:asset:press-1"
    [manual] = shell.files
    assert (manual.path, manual.content_type, manual.data) == (
        "/aasx/docs/manual.pdf",
        "application/pdf",
        PDF,
    )


@pytest.mark.parametrize(
    ("name", "data", "problem"),
    [
        ("../evil.txt", b"x", "outside the package"),
        ("/etc/passwd", b"x", "outside the package"),
        ("aasx\\..\\evil", b"x", "outside the package"),
        ("bomb.bin", b"\0" * 2_000_000, "unpacks to too much"),
        ("aasx/evil.xml", b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>',
         "DTD or entities"),
        ("aasx/broken.xml", b"<x>", "not well-formed"),
    ],
)  # fmt: skip
def test_hostile_packages_are_refused(name: str, data: bytes, problem: str) -> None:
    with pytest.raises(PackageError, match=problem):
        read_package(with_part(machine_package(), name, data))


EVIL = b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>'


@pytest.mark.parametrize(
    ("name", "rule"),
    [
        ("aasx/env.dat", '<Default Extension="dat" ContentType="application/xml"/>'),
        ("aasx/Env.bin", '<Override PartName="/AASX/ENV.BIN" ContentType="text/xml; q=1"/>'),
        ("aasx/env", '<Override PartName="/aasx/env" ContentType="application/aas+xml"/>'),
    ],
)  # fmt: skip
def test_parts_typed_xml_are_checked_whatever_their_name(name: str, rule: str) -> None:
    """BaSyx reads a part as XML by the content type the package gives it."""
    package = with_type(with_part(machine_package(), name, EVIL), rule)
    with pytest.raises(PackageError, match=f"{name!r} declares a DTD or entities"):
        read_package(package)
    assert read_package(with_type(with_part(machine_package(), name, b"<x/>"), rule))


def test_parts_in_pieces_are_refused() -> None:
    """The OPC reader puts pieces together: none is XML a check could parse alone."""
    package = with_part(machine_package(), "aasx/env.xml/[0].piece", EVIL[:30])
    package = with_part(package, "aasx/env.xml/[1].last.piece", EVIL[30:])
    with pytest.raises(PackageError, match="a piece of a part"):
        read_package(package)


def test_limits_and_what_is_no_package() -> None:
    with pytest.raises(PackageError, match="not a zip"):
        read_package(b"%PDF-1.4 not a package")
    with pytest.raises(PackageError, match="parts: at most 3"):
        read_package(machine_package(), Limits(max_parts=3))
    with pytest.raises(PackageError, match="larger than"):
        read_package(machine_package(), Limits(max_part=10))
