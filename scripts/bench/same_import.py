"""Whether the DXF importer gives, on a drawing of your own, what the importer of 0.7.0
gave (iteration 17): the same shapes, in the same order. Prints numbers only, never a
layer's name nor a block's, so it can run on a plant's drawing that stays on its machine:

    docker compose run --rm -T -v /path/to/drawings:/drawings:ro tools bash -c \\
      'cd backend && uv run python ../scripts/bench/same_import.py /drawings/plan.dxf \\
         --source "{skip_hidden: true, merge: true}"'

`--source` is the drawing's source as a site manifest writes it (YAML), without `file`.
Each source is imported by both importers, and timed.
"""

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from floormesh.mapping.importers.dxf import DxfImporter
from floormesh.mapping.manifest import SourceSpec
from floormesh.yamlio import load_yaml
from tests.mapping.dxf_reference import ReferenceDxfImporter
from tests.mapping.oracle import differences


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("file", help="a DXF drawing")
    parser.add_argument("--source", action="append", default=[], help="YAML, without file")
    args = parser.parse_args()
    data = Path(args.file).read_bytes()
    same = True
    for given in args.source or ["{}"]:
        source = SourceSpec.model_validate({**(load_yaml(given) or {}), "file": "drawing.dxf"})
        started = time.perf_counter()
        expected = ReferenceDxfImporter().load(data, source)
        reference_s = time.perf_counter() - started
        started = time.perf_counter()
        got = DxfImporter().load(data, source)
        now_s = time.perf_counter() - started
        found = differences(expected, got)
        same = same and not found
        print(
            json.dumps(
                {
                    "shapes": len(expected.shapes),
                    "differences": len(found),
                    # Where they differ, by index only: shape 12, not its layer.
                    "first": [problem.split(":")[0] for problem in found[:5]],
                    "reference_s": round(reference_s, 1),
                    "now_s": round(now_s, 1),
                }
            )
        )
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
