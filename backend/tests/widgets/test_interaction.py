"""Moving entities by hand: the widget's capability and the entity's tags (ADR-0017)."""

import pytest
from pydantic import ValidationError

from floormesh.widgets.engine import resolve_interaction
from floormesh.widgets.models import Interaction, WidgetSpec

BASE = {"view2d": {"icon": "icon.svg", "size": [1, 1]}}


def test_widgets_declare_what_people_may_do_with_their_entities() -> None:
    spec = WidgetSpec.model_validate(
        {
            "id": "cart",
            "match": {"kind": "cart"},
            "base": BASE,
            "interaction": {
                "draggable": True,
                "rotatable": True,
                "snap": 0.5,
                "within": ["picking", "storage"],
                "create": True,
            },
        }
    )

    assert spec.interaction == Interaction(
        draggable=True, rotatable=True, snap=0.5, within=("picking", "storage"), create=True
    )
    assert WidgetSpec.model_validate({"id": "agv", "base": BASE}).interaction is None
    with pytest.raises(ValidationError):
        WidgetSpec.model_validate({"id": "x", "base": BASE, "interaction": {"snap": -1}})
    with pytest.raises(ValidationError):
        WidgetSpec.model_validate({"id": "x", "base": BASE, "interaction": {"within": ["Bad"]}})


@pytest.mark.parametrize(
    ("draggable", "tags", "movable"),
    [
        (True, (), True),
        (False, (), False),
        (False, ("draggable",), True),  # the entity allows it
        (True, ("locked",), False),  # the entity forbids it
        (False, ("draggable", "locked"), False),  # locked wins
    ],
)
def test_entity_tags_override_the_widget(
    draggable: bool, tags: tuple[str, ...], movable: bool
) -> None:
    resolved = resolve_interaction(Interaction(draggable=draggable, snap=0.25), tags)

    assert (resolved is not None) == movable
    if resolved is not None:
        assert (resolved.draggable, resolved.snap) == (True, 0.25)


def test_widgets_without_interaction_move_only_with_their_tag() -> None:
    assert resolve_interaction(None, ()) is None
    resolved = resolve_interaction(None, ("draggable",))
    assert resolved is not None
    assert (resolved.rotatable, resolved.within) == (False, ())
