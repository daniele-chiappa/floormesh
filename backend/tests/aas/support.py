"""AASX packages for tests: a machine's shell with a nameplate, technical data and a manual."""

import io
import zipfile

PDF = b"%PDF-1.4\n% a manual\n"


def machine_package(
    asset_id: str = "urn:example:asset:press-1", aas_id: str = "urn:example:aas:press-1"
) -> bytes:
    """A shell for a press: its nameplate (with a manual) and its rated power."""
    from basyx.aas import model
    from basyx.aas.adapter import aasx

    nameplate = model.Submodel(
        "urn:example:submodel:press-1:nameplate",
        id_short="Nameplate",
        semantic_id=model.ExternalReference(
            (
                model.Key(
                    model.KeyTypes.GLOBAL_REFERENCE,
                    "https://admin-shell.io/idta/nameplate/3/0/Nameplate",
                ),
            )
        ),
        submodel_element=[
            model.Property("ManufacturerName", model.datatypes.String, "Presse Rossi"),
            model.Property("SerialNumber", model.datatypes.String, "PR-2024-117"),
            model.File("Manual", "application/pdf", "/aasx/docs/manual.pdf"),
        ],
    )
    technical = model.Submodel(
        "urn:example:submodel:press-1:technical-data",
        id_short="TechnicalData",
        submodel_element=[
            model.SubmodelElementCollection(
                "GeneralInformation",
                value=[model.Property("NominalPower", model.datatypes.Double, 15.5)],
            )
        ],
    )
    shell = model.AssetAdministrationShell(
        model.AssetInformation(model.AssetKind.INSTANCE, global_asset_id=asset_id),
        aas_id,
        id_short="Press1",
        submodel={
            model.ModelReference.from_referable(nameplate),
            model.ModelReference.from_referable(technical),
        },
    )
    objects = model.DictIdentifiableStore([shell, nameplate, technical])
    files = aasx.DictSupplementaryFileContainer()  # type: ignore[no-untyped-call]
    files.add_file("/aasx/docs/manual.pdf", io.BytesIO(PDF), "application/pdf")
    out = io.BytesIO()
    with aasx.AASXWriter(out) as writer:
        writer.write_aas(aas_ids=[aas_id], object_store=objects, file_store=files)
    return out.getvalue()


def with_part(package: bytes, name: str, data: bytes, *, stored: bool = False) -> bytes:
    """A package with one more part, or one replaced (a hostile one, for tests)."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(package)) as source, zipfile.ZipFile(out, "w") as target:
        for item in source.infolist():
            if item.filename != name:
                target.writestr(item, source.read(item))
        target.writestr(name, data, zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)
    return out.getvalue()


def with_type(package: bytes, rule: str) -> bytes:
    """A package whose `[Content_Types].xml` has one more rule (`<Default …/>`, `<Override …/>`)."""
    with zipfile.ZipFile(io.BytesIO(package)) as source:
        types = source.read("[Content_Types].xml")
    return with_part(
        package, "[Content_Types].xml", types.replace(b"</Types>", rule.encode() + b"</Types>")
    )
