"""Where heavy map work spends its time (iteration 17): phases timed while asked for."""

import asyncio
import io

from ezdxf import units
from ezdxf.filemanagement import new as new_drawing

from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.manifest import FloorSpec, LayerRule, SiteManifest, SourceSpec
from floormesh.mapping.phases import phase, timing


def drawing() -> bytes:
    doc = new_drawing("R2018", setup=False)
    doc.units = units.M
    doc.modelspace().add_line((0, 0), (10, 0), dxfattribs={"layer": "WALLS"})
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


def test_phases_add_up_by_name_and_nest() -> None:
    with timing() as phases:
        for _ in range(2):
            with phase("import"), phase("import.read"):
                pass
        with phase("scene"):
            pass

    assert set(phases.seconds) == {"import", "import.read", "scene"}
    assert phases.seconds["import"] >= phases.seconds["import.read"] >= 0


def test_outside_timing_a_phase_is_nothing() -> None:
    with phase("import"):
        pass
    with timing() as phases:
        pass

    assert phases.seconds == {}


async def test_work_in_a_worker_thread_is_timed_too() -> None:
    def work() -> None:
        with phase("import"):
            pass

    with timing() as phases:
        await asyncio.to_thread(work)

    assert "import" in phases.seconds


def test_a_build_tells_its_phases() -> None:
    manifest = SiteManifest(
        site="hall",
        floors=(FloorSpec(id="A", sources=(SourceSpec(file="plan.dxf", merge=True),)),),
        layer_rules=(LayerRule(match=".*", generator="passthrough"),),
    )
    with timing() as phases:
        SitePipeline().build_floor(manifest, "A", {"plan.dxf": drawing()})

    assert {
        "import", "import.read", "import.walk", "import.merge", "generate", "finish", "scene"
    } <= set(phases.seconds)  # fmt: skip
