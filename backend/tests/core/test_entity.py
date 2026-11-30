from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from floormesh.core.entity import Entity, EntityPatch, PatchError, Position, apply_patch

T0 = datetime(2026, 9, 26, 12, 0, tzinfo=UTC)
POSITION = Position(x=1.0, y=2.0, floor="A1", ts_source=T0, ts_received=T0)


def agv(**overrides: object) -> Entity:
    fields: dict[str, object] = {
        "id": "agv-07",
        "kind": "agv",
        "source": "sim",
        "position": POSITION,
        "status": "idle",
        "attributes": {"battery": 80, "load": False},
        "tags": ["line-3"],
    }
    fields.update(overrides)
    return Entity.model_validate(fields)


class TestEntity:
    def test_minimal_entity_has_empty_defaults(self) -> None:
        entity = Entity(id="s1", kind="sensor", source="sim")

        assert entity.position is None
        assert entity.status is None
        assert entity.attributes == {}
        assert entity.tags == ()

    @pytest.mark.parametrize("entity_id", ["agv-07", "fleet-a:agv-07", "A1.dock_2"])
    def test_accepts_valid_ids(self, entity_id: str) -> None:
        assert agv(id=entity_id).id == entity_id

    @pytest.mark.parametrize("entity_id", ["", "-agv", "agv/07", "agv 07", "x" * 129])
    def test_rejects_invalid_ids(self, entity_id: str) -> None:
        with pytest.raises(ValidationError, match="id"):
            agv(id=entity_id)

    @pytest.mark.parametrize("kind", ["AGV", "1agv", "agv kind"])
    def test_kind_is_a_lower_case_slug(self, kind: str) -> None:
        with pytest.raises(ValidationError, match="kind"):
            agv(kind=kind)

    def test_tags_are_deduplicated_preserving_order(self) -> None:
        assert agv(tags=["b", "a", "b", "c", "a"]).tags == ("b", "a", "c")

    def test_attributes_must_be_json_values(self) -> None:
        with pytest.raises(ValidationError, match="attributes"):
            agv(attributes={"when": {1, 2}})


class TestApplyPatch:
    def test_creates_an_entity(self) -> None:
        patch = EntityPatch(
            id="agv-07",
            source="sim",
            kind="agv",
            position=POSITION,
            attributes={"battery": 80, "ghost": None},
            tags=("line-3",),
        )

        entity = apply_patch(None, patch)

        assert entity == Entity(
            id="agv-07",
            kind="agv",
            source="sim",
            position=POSITION,
            attributes={"battery": 80},
            tags=("line-3",),
        )

    def test_creation_requires_a_kind(self) -> None:
        with pytest.raises(PatchError, match="kind is missing"):
            apply_patch(None, EntityPatch(id="agv-07", source="sim"))

    def test_only_explicitly_set_fields_change(self) -> None:
        current = agv()

        updated = apply_patch(current, EntityPatch(id="agv-07", source="sim", status="error"))

        assert updated.status == "error"
        assert updated.model_dump(exclude={"status"}) == current.model_dump(exclude={"status"})

    def test_explicit_null_clears_status_and_position(self) -> None:
        patch = EntityPatch.model_validate(
            {"id": "agv-07", "source": "sim", "status": None, "position": None}
        )

        updated = apply_patch(agv(), patch)

        assert updated.status is None
        assert updated.position is None

    def test_attributes_are_merged_and_null_removes_a_key(self) -> None:
        patch = EntityPatch(
            id="agv-07", source="sim", attributes={"battery": 15, "load": None, "lift": 0.4}
        )

        assert apply_patch(agv(), patch).attributes == {"battery": 15, "lift": 0.4}

    def test_null_attributes_clear_them_all(self) -> None:
        patch = EntityPatch.model_validate({"id": "agv-07", "source": "sim", "attributes": None})

        assert apply_patch(agv(), patch).attributes == {}

    def test_tags_are_replaced(self) -> None:
        patch = EntityPatch(id="agv-07", source="sim", tags=("line-4", "line-4"))

        assert apply_patch(agv(), patch).tags == ("line-4",)

    def test_empty_patch_returns_the_same_entity(self) -> None:
        current = agv()

        assert apply_patch(current, EntityPatch(id="agv-07", source="sim")) is current

    def test_does_not_mutate_its_inputs(self) -> None:
        current = agv()
        attributes_before = dict(current.attributes)

        apply_patch(current, EntityPatch(id="agv-07", source="sim", attributes={"battery": 1}))

        assert current.attributes == attributes_before

    def test_refuses_a_patch_for_another_entity(self) -> None:
        with pytest.raises(PatchError, match="applied to entity"):
            apply_patch(agv(), EntityPatch(id="agv-08", source="sim"))

    def test_refuses_a_patch_from_another_source(self) -> None:
        with pytest.raises(PatchError, match="owned by source 'sim'"):
            apply_patch(agv(), EntityPatch(id="agv-07", source="mqtt", status="idle"))

    def test_kind_cannot_be_cleared(self) -> None:
        with pytest.raises(ValidationError, match="kind cannot be cleared"):
            EntityPatch.model_validate({"id": "agv-07", "source": "sim", "kind": None})
