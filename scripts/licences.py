#!/usr/bin/env python3
"""The licences of what a release ships, against those that go with Apache-2.0.

    docker run --rm -v "$PWD/scripts:/scripts:ro" --entrypoint python <image> \
      /scripts/licences.py --dump > python-licences.json
    scripts/licences.py --python python-licences.json --npm npm-licences.json

`--dump`, run with the image's Python, writes the licences of the packages installed
there, what the server runs, as their metadata say them: `License-Expression`, else
the trove classifiers, else the `License` text. (An SBOM made by syft misses the
classifiers.) `--npm` is `license-checker --production --json` of the frontend: the
web client's bundle is made of those. It prints every licence with its packages, and
fails when a package has none, or only licences not on the list: those need a look
(and an entry in ALLOWED or ALIASES, with the reason) before a release.
"""

import argparse
import json
import re
import sys
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Final

ALLOWED: Final = frozenset(
    {
        "0BSD", "Apache-2.0", "BlueOak-1.0.0", "BSD-2-Clause", "BSD-3-Clause", "CC0-1.0",
        "CC-BY-4.0", "ISC", "MIT", "MIT-0", "MIT-CMU", "PSF-2.0", "Python-2.0", "Unlicense",
        "Zlib",
        # Weak copyleft, on files of their own: shipped unchanged, their source is theirs.
        "MPL-2.0",
        # Weak copyleft for a library imported as it is, its source in the image, which
        # whoever runs it may replace: asyncua, OPC UA's (ADR-0054).
        "LGPL-3.0-or-later",
    }
)  # fmt: skip
"""Licences that go with Apache-2.0 for what FloorMesh ships (permissive, or weak copyleft
kept to the files or the library it covers)."""

ALIASES: Final = {
    "mit license": "MIT",
    "apache license 2.0": "Apache-2.0",
    "apache software license": "Apache-2.0",
    "apache 2.0": "Apache-2.0",
    "bsd license": "BSD-3-Clause",
    "new bsd license": "BSD-3-Clause",
    "isc license (iscl)": "ISC",
    "python software foundation license": "PSF-2.0",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
    "the unlicense (unlicense)": "Unlicense",
    "psfl": "PSF-2.0",
    "bsd 3-clause": "BSD-3-Clause",
    "gnu lesser general public license v3 or later (lgplv3+)": "LGPL-3.0-or-later",
}
"""What package metadata write instead of SPDX identifiers (Python's trove classifiers)."""


def normalized(licence: str) -> str:
    return ALIASES.get(licence.strip().lower(), licence.strip())


def acceptable(expression: str) -> bool:
    """Classifiers joined by `;` need one of them; each is a name package metadata use
    (`ALIASES`) or an SPDX expression: `A OR B` needs one, `A AND B` both, AND before
    OR, parentheses group, and `A WITH exception` is A."""
    parts = [part.strip() for part in expression.split(";") if part.strip()]
    return bool(parts) and any(_spdx(part) for part in parts)


def _spdx(text: str) -> bool:
    if text.lower() in ALIASES:
        return ALIASES[text.lower()] in ALLOWED
    tokens = re.findall(r"\(|\)|[^\s()]+", text)
    position = 0

    def peek() -> str:
        return tokens[position].upper() if position < len(tokens) else ""

    def either() -> bool:
        nonlocal position
        value = both()
        while peek() == "OR":
            position += 1
            right = both()
            value = value or right
        return value

    def both() -> bool:
        nonlocal position
        value = one()
        while peek() == "AND":
            position += 1
            right = one()
            value = value and right
        return value

    def one() -> bool:
        nonlocal position
        if peek() == "(":
            position += 1
            value = either()
            if peek() != ")":
                raise ValueError(text)
            position += 1
            return value
        if position >= len(tokens) or peek() in {"AND", "OR", ")"}:
            raise ValueError(text)
        name = tokens[position]
        position += 1
        if peek() == "WITH":  # an exception adds permissions: the licence decides
            position += 2
        return normalized(name) in ALLOWED

    try:
        value = either()
    except (ValueError, IndexError):
        return False
    return value and position == len(tokens)  # a name that is not SPDX: not known


def dump() -> list[dict[str, Any]]:
    """The licences of the packages of this Python, as their metadata say them."""
    from importlib import metadata

    packages = []
    for dist in metadata.distributions():
        meta = dist.metadata
        classifiers = [
            c.split(" :: ")[-1]
            for c in meta.get_all("Classifier") or []
            if c.startswith("License ::") and c.split(" :: ")[-1] != "OSI Approved"
        ]
        packages.append({
            "name": meta["Name"],
            "version": dist.version,
            "expression": meta.get("License-Expression"),
            "license": meta.get("License"),
            "classifiers": classifiers,
        })  # fmt: skip
    return sorted(packages, key=lambda p: str(p["name"]).lower())


def python_packages(packages: list[dict[str, Any]]) -> Iterable[tuple[str, str]]:
    """(name@version, licence) of `--dump`: its expression, else its classifiers (any of
    them), else a short `License` text (a whole licence pasted there says nothing)."""
    for package in packages:
        text = (package.get("license") or "").strip()
        licence = (
            package.get("expression")
            or "; ".join(package.get("classifiers") or [])
            or (text if len(text) < 80 and "\n" not in text else "")
        )
        yield f"{package['name']}@{package['version']}", licence


def npm_packages(report: dict[str, Any]) -> Iterable[tuple[str, str]]:
    """(name@version, licence) of `license-checker --json`; the frontend and its workspaces
    left out: they are this repository, and license-checker calls every private package
    UNLICENSED, whatever its `license` says."""
    for package, info in report.items():
        if package.startswith("@floormesh/") and info.get("private"):
            continue
        licences = info.get("licenses", "")
        yield package, " OR ".join(licences) if isinstance(licences, list) else licences


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--dump", action="store_true", help="the licences of this Python's packages"
    )
    parser.add_argument("--python", type=Path)
    parser.add_argument("--npm", type=Path)
    args = parser.parse_args(argv)
    if args.dump:
        print(json.dumps(dump(), indent=1))
        return 0
    if args.python is None or args.npm is None:
        parser.error("--python and --npm are both needed")
    packages = [
        *(("python", *p) for p in python_packages(json.loads(args.python.read_text()))),
        *(("npm", *p) for p in npm_packages(json.loads(args.npm.read_text()))),
    ]
    by_licence: dict[str, list[str]] = defaultdict(list)
    refused = []
    for ecosystem, package, licence in packages:
        by_licence[licence or "(none)"].append(f"{ecosystem}:{package}")
        if not acceptable(licence):
            refused.append((ecosystem, package, licence or "(none)"))
    for licence, names in sorted(by_licence.items(), key=lambda item: -len(item[1])):
        print(f"{len(names):4}  {licence}")
    if refused:
        print(f"\n{len(refused)} package(s) need a look:", file=sys.stderr)
        for ecosystem, package, licence in refused:
            print(f"  {ecosystem}:{package}  {licence}", file=sys.stderr)
        return 1
    print(f"\n{len(packages)} packages, every licence goes with Apache-2.0.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
