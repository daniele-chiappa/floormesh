"""Base class for models that are part of the public contracts."""

from pydantic import BaseModel, ConfigDict


class ContractModel(BaseModel):
    """Immutable, strictly validated model exported to the shared contracts.

    - Unknown fields are rejected, so typos in configuration or payloads fail loudly.
    - Instances are frozen: the same object can be shared between subscribers.
    - NaN and infinity are rejected: they have no JSON representation.
    - Fields with defaults are still *required* in the serialization schema,
      because the backend always emits them; generated client types therefore
      never mark them optional.
    - Attribute docstrings become field descriptions in the JSON Schema.
    """

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
        json_schema_serialization_defaults_required=True,
        use_attribute_docstrings=True,
    )
