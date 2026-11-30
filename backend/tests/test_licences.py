"""scripts/licences.py: what a release ships, against the licences that go with Apache-2.0."""

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "licences.py"
spec = importlib.util.spec_from_file_location("licences", SCRIPT)
assert spec is not None
assert spec.loader is not None
licences = importlib.util.module_from_spec(spec)
spec.loader.exec_module(licences)


@pytest.mark.parametrize(
    ("expression", "ok"),
    [
        ("MIT", True),
        ("MIT License", True),
        ("MIT-CMU", True),  # Pillow's
        ("Apache Software License; BSD License", True),
        ("Mozilla Public License 2.0 (MPL 2.0)", True),
        ("EPL-2.0 OR BSD-3-Clause", True),
        ("BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0", True),
        ("(MIT OR Apache-2.0)", True),
        ("Apache-2.0 WITH LLVM-exception", True),
        ("GPL-3.0-only", False),
        ("GPL-3.0-only AND (MIT OR BSD-3-Clause)", False),  # GPL all the same
        ("MIT AND GPL-3.0-only", False),
        ("LGPL-2.1-or-later OR MIT", True),
        ("GNU Lesser General Public License v3 or later (LGPLv3+)", True),  # asyncua
        ("LGPL-3.0-or-later", True),
        ("LGPL-2.1-only", False),
        ("Some Licence of Its Own", False),
        ("", False),
        ("MIT OR", False),
    ],
)
def test_expressions(expression: str, ok: bool) -> None:
    assert licences.acceptable(expression) is ok


def test_a_release_with_a_package_to_look_at_fails(tmp_path: Path) -> None:
    python = [
        {"name": "fastapi", "version": "1", "expression": "MIT", "license": None,
         "classifiers": []},
        {"name": "dateutil", "version": "2", "expression": None, "license": "Dual License",
         "classifiers": ["BSD License", "Apache Software License"]},
        {"name": "odd", "version": "3", "expression": None, "license": "(the whole licence…)\n",
         "classifiers": []},
    ]  # fmt: skip
    npm = {
        "vue@3": {"licenses": "MIT"},
        # As license-checker says the frontend and its workspaces (release 0.6.0's failed).
        "@floormesh/frontend@0.1.0": {"licenses": "UNLICENSED", "private": True},
        "@floormesh/engine@0.0.0": {"licenses": "UNLICENSED", "private": True},
    }
    (tmp_path / "python.json").write_text(json.dumps(python))
    (tmp_path / "npm.json").write_text(json.dumps(npm))
    args = ["--python", str(tmp_path / "python.json"), "--npm", str(tmp_path / "npm.json")]
    assert licences.main(args) == 1  # odd says nothing; the repository's own are not asked
    python.pop()
    (tmp_path / "python.json").write_text(json.dumps(python))
    assert licences.main(args) == 0
    npm["@floormesh/published@1"] = {"licenses": "UNLICENSED"}  # not one of ours
    (tmp_path / "npm.json").write_text(json.dumps(npm))
    assert licences.main(args) == 1


def test_the_dump_reads_this_pythons_packages() -> None:
    by_name = {p["name"].lower(): p for p in licences.dump()}
    assert "pytest" in by_name
    assert next(licences.python_packages([by_name["pytest"]]))[1]  # it says a licence
