"""A site stored as a directory: `site.yaml` plus the source files it references."""

from pathlib import Path
from typing import Final

from floormesh.mapping.manifest import SiteManifest
from floormesh.yamlio import load_yaml

MANIFEST_NAME: Final = "site.yaml"


def load_site_directory(root: Path) -> tuple[SiteManifest, dict[str, bytes]]:
    """Read the manifest and every source file it references (missing ones are left out)."""
    manifest = SiteManifest.model_validate(
        load_yaml((root / MANIFEST_NAME).read_text(encoding="utf-8"))
    )
    base = root.resolve()
    files: dict[str, bytes] = {}
    for name in manifest.files:
        path = (base / name).resolve()
        if base not in path.parents:  # defence in depth: the manifest already refuses '..'
            raise ValueError(f"source file {name!r} is outside the site directory")
        if path.is_file():
            files[name] = path.read_bytes()
    return manifest, files
