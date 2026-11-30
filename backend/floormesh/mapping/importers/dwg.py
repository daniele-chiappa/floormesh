"""DWG importer: converts to DXF with an external tool, then imports the DXF.

DWG is a proprietary format without a reliable pure-Python reader. Supported
converters, looked up on the server's PATH (or `FLOORMESH_DWG_CONVERTER`):

- LibreDWG's `dwg2dxf` (GPLv3, run as a separate program);
- the ODA File Converter, `ODAFileConverter` (freeware, proprietary licence).

Neither is shipped with FloorMesh.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import ClassVar, Final

from floormesh.mapping.importers import ImportResult, SourceImportError
from floormesh.mapping.importers.dxf import DxfImporter
from floormesh.mapping.manifest import SourceSpec

CONVERTERS: Final = ("dwg2dxf", "ODAFileConverter")
TIMEOUT_SECONDS: Final = 120

MISSING_CONVERTER: Final = (
    "DWG files need an external converter on the server: install LibreDWG (dwg2dxf) "
    "or the ODA File Converter (ODAFileConverter), set FLOORMESH_DWG_CONVERTER to its "
    "path, or convert the file to DXF before uploading it"
)


def find_converter() -> Path | None:
    if configured := os.environ.get("FLOORMESH_DWG_CONVERTER"):
        return Path(configured)
    for name in CONVERTERS:
        if found := shutil.which(name):
            return Path(found)
    return None


def convert_to_dxf(data: bytes, file: str) -> tuple[bytes, str]:
    """The DXF a DWG file converts to, and the converter's name."""
    converter = find_converter()
    if converter is None:
        raise SourceImportError(f"{file}: {MISSING_CONVERTER}")
    with tempfile.TemporaryDirectory(prefix="floormesh-dwg-") as work:
        inbox, outbox = Path(work, "in"), Path(work, "out")
        inbox.mkdir()
        outbox.mkdir()
        dwg = inbox / "source.dwg"
        dwg.write_bytes(data)
        if converter.name.startswith("ODAFileConverter"):
            command = [str(converter), str(inbox), str(outbox), "ACAD2018", "DXF", "0", "1"]
        else:
            command = [str(converter), "-y", "-o", str(outbox / "source.dxf"), str(dwg)]
        try:
            completed = subprocess.run(  # noqa: S603 - fixed argument list, no shell
                command, capture_output=True, timeout=TIMEOUT_SECONDS, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise SourceImportError(f"{file}: DWG conversion failed: {error}") from None
        converted = next(outbox.glob("*.dxf"), None)
        if converted is None:
            stderr = completed.stderr.decode(errors="replace").strip()[-300:]
            raise SourceImportError(
                f"{file}: DWG conversion produced no DXF (exit {completed.returncode})"
                + (f": {stderr}" if stderr else "")
            )
        return converted.read_bytes(), converter.name


class DwgImporter:
    extensions: ClassVar[tuple[str, ...]] = ("dwg",)

    def load(self, data: bytes, source: SourceSpec) -> ImportResult:
        dxf, converter = convert_to_dxf(data, source.file)
        result = DxfImporter().load(dxf, source)
        result.warnings.insert(0, f"converted from DWG with {converter}")
        return result
