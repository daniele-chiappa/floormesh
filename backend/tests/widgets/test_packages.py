import shutil
from pathlib import Path

import pytest

from floormesh.core.entity import Entity
from floormesh.widgets.files import MAX_TEMPLATE_BYTES, file_problems, svg_problems
from floormesh.widgets.package import WidgetError, build_package, load_package
from floormesh.widgets.registry import WidgetRegistry

EXAMPLES = Path(__file__).resolve().parents[3] / "examples" / "widgets"


@pytest.fixture(scope="module")
def registry() -> WidgetRegistry:
    return WidgetRegistry.load([EXAMPLES])


def test_the_sample_widgets_load(registry: WidgetRegistry) -> None:
    assert registry.ids == [
        "access-point",
        "actuator",
        "agv-generic",
        "air-meter",
        "badge-reader",
        "cabinet",
        "camera",
        "card",
        "cart",
        "door",
        "door-contact",
        "elevator",
        "energy-meter",
        "ethernet-cable",
        "extinguisher",
        "fiber-cable",
        "forklift",
        "gas-meter",
        "gate",
        "generic",
        "generic-link",
        "machine",
        "meter-branch",
        "meter-measures",
        "person",
        "radio-receiver",
        "sectional-door",
        "sensor",
        "siren",
        "survey-robot",
        "switch",
        "time-clock",
        "water-meter",
        "wifi-association",
        "wifi-candidate",
        "window",
        "workbench",
    ]
    agv = registry.get("agv-generic")
    assert agv is not None
    assert set(agv.meshes) == {"icon.svg", "fallback"}
    assert "popup-danger.html" in agv.files
    assert set(agv.layers) == {
        "base",
        "state:error",
        "state:low-battery",
        "state:loaded",
        "event:0",
        "event:1",
    }


@pytest.mark.parametrize(
    ("kind", "tags", "widget"),
    [
        ("agv", (), "agv-generic"),
        ("person", (), "person"),
        # `extinguisher` has no `match`: it is only drawn where named (a fixture).
        ("robot", (), "generic"),
    ],
)
def test_the_most_specific_widget_wins(
    registry: WidgetRegistry, kind: str, tags: tuple[str, ...], widget: str
) -> None:
    entity = Entity(id="e", kind=kind, source="s", tags=tags)

    assert registry.match(entity).id == widget


def copy(tmp_path: Path, name: str = "agv-generic") -> Path:
    target = tmp_path / name
    shutil.copytree(EXAMPLES / name, target)
    return target


def test_missing_files_are_all_reported(tmp_path: Path) -> None:
    root = copy(tmp_path)
    (root / "popup-error.html").unlink()
    (root / "offline.svg").unlink()

    with pytest.raises(
        WidgetError, match=r"missing file 'popup-error\.html'.*missing file 'offline\.svg'"
    ):
        load_package(root)


def test_every_declared_part_must_be_in_the_icon(tmp_path: Path) -> None:
    root = copy(tmp_path)
    icon = (root / "icon.svg").read_text().replace('data-part="battery"', "")
    (root / "icon.svg").write_text(icon)

    with pytest.raises(WidgetError, match=r"declared part.*battery.*not in any icon"):
        load_package(root)


def test_templates_are_limited(tmp_path: Path) -> None:
    root = copy(tmp_path)
    (root / "popup.html").write_text("x" * (65 * 1024))

    with pytest.raises(WidgetError, match="larger than 64 KiB"):
        load_package(root)


def test_invalid_definitions_and_duplicates(tmp_path: Path) -> None:
    root = copy(tmp_path)
    (root / "widget.yaml").write_text("id: Bad Id\nbase: {}\n")

    with pytest.raises(WidgetError, match=r"invalid widget\.yaml"):
        load_package(root)
    good = load_package(EXAMPLES / "sensor")
    with pytest.raises(WidgetError, match="two widgets are called 'sensor'"):
        WidgetRegistry([good, good])


def test_a_package_builds_from_files_in_memory_like_from_a_directory(
    registry: WidgetRegistry,
) -> None:
    on_disk = registry.get("cart")
    assert on_disk is not None
    assert on_disk.system is True
    assert set(on_disk.sources) >= {"icon.svg"}
    assert on_disk.document["id"] == "cart"

    in_memory = build_package(on_disk.document, on_disk.sources, label="cart", system=False)

    assert in_memory.system is False
    assert in_memory.spec == on_disk.spec
    assert in_memory.meshes == on_disk.meshes
    assert in_memory.files == on_disk.files
    assert in_memory.checksum == on_disk.checksum


def test_build_problems_are_listed_one_by_one() -> None:
    document = {
        "id": "crate",
        "parts": ["lid"],
        "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}, "templates": {"popup": "p.html"}},
    }

    with pytest.raises(WidgetError) as missing:
        build_package(document, {}, label="crate")
    assert missing.value.problems == ("missing file 'icon.svg'", "missing file 'p.html'")

    unsafe = b'<svg xmlns="http://www.w3.org/2000/svg" onclick="x()"><rect/></svg>'
    with pytest.raises(WidgetError) as refused:
        build_package(document, {"icon.svg": unsafe, "p.html": b"<p/>"}, label="crate")
    assert refused.value.problems == ("icon.svg: event handlers (onclick) are not allowed",)

    with pytest.raises(WidgetError) as invalid:
        build_package({"id": "crate"}, {}, label="crate")
    assert invalid.value.problems[0].startswith("invalid definition:")


@pytest.mark.parametrize(
    "svg",
    [
        b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><a href="javascript:x()"><rect/></a></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><rect style="fill:url(http://x/y)"/></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><image href="data:image/png;base64,AA"/></svg>',
    ],
)
def test_svg_files_may_not_run_or_fetch_anything(svg: bytes) -> None:
    assert svg_problems(svg)


def test_svg_files_may_reference_themselves() -> None:
    svg = b"""<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">
      <defs><linearGradient id="g"/></defs>
      <rect style="fill:url(#g)" data-part="body"/><use xlink:href="#g"/>
    </svg>"""
    assert svg_problems(svg) == []


def test_files_are_checked_by_kind() -> None:
    assert file_problems("popup.html", b"<p>{{id}}</p>") == []
    assert file_problems("tooltip.mustache", "Café".encode()) == []
    assert file_problems("popup.html", b"x" * (MAX_TEMPLATE_BYTES + 1)) == [
        "'popup.html' is larger than 64 KiB"
    ]
    assert "only these kinds of files" in file_problems("model.gltf", b"{}")[0]


def test_every_sample_widget_has_a_3d_model(registry: WidgetRegistry) -> None:
    flat = [
        p.id
        for p in registry.packages()
        if p.spec.type == "entity"
        and "fallback" not in p.meshes
        and not any(n.endswith(".glb") for n in p.meshes)
    ]
    assert flat == []  # none lies flat in 3D
