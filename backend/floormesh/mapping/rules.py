"""Trying layer rules on layer names, for the rules editor (spec §8).

The editor sends rules as people are writing them and the floors' layer
names; the answer says, rule by rule, what is wrong, and layer by layer,
which rule matches, which generator and parameters it gets (named groups
included) and why it would fail. Python's regular expressions decide, as
they do in the pipeline.
"""

from collections.abc import Sequence
from typing import Any

from pydantic import JsonValue, ValidationError

from floormesh.core.model import ContractModel
from floormesh.mapping.generators import GeneratorRegistry, UnknownGeneratorError
from floormesh.mapping.manifest import LayerRule


class GeneratorInfo(ContractModel):
    name: str
    description: str | None
    params_schema: dict[str, JsonValue]
    """JSON Schema of the generator's parameters (a layer rule's `params`)."""


class RuleTest(ContractModel):
    rules: tuple[dict[str, JsonValue], ...]
    """Layer rules as written (`match`, `generator`, `params`), maybe invalid."""

    layers: tuple[str, ...] = ()


class RuleProblem(ContractModel):
    rule: int
    """1-based, as the editor numbers rules."""

    problem: str


class LayerMatch(ContractModel):
    layer: str
    rule: int | None
    """1-based index of the first matching rule, or `null`: the layer is skipped."""

    generator: str | None
    params: dict[str, JsonValue]
    problem: str | None
    """Why its shapes would not build (invalid parameters for the generator)."""


class RuleTestResult(ContractModel):
    problems: tuple[RuleProblem, ...]
    layers: tuple[LayerMatch, ...]


MAX_LAYERS = 2000


def generator_infos(registry: GeneratorRegistry) -> list[GeneratorInfo]:
    infos = []
    for name in registry.names:
        generator = registry.get(name)
        doc = (type(generator).__doc__ or "").strip().splitlines()
        infos.append(
            GeneratorInfo(
                name=name,
                description=doc[0] if doc else None,
                params_schema=generator.params_model.model_json_schema(),
            )
        )
    return infos


def _first_error(error: ValidationError) -> str:
    item = error.errors()[0]
    location = ".".join(str(part) for part in item["loc"])
    return f"{location}: {item['msg']}" if location else item["msg"]


def try_rules(
    raw_rules: Sequence[dict[str, Any]], layers: Sequence[str], registry: GeneratorRegistry
) -> RuleTestResult:
    problems: list[RuleProblem] = []
    rules: list[tuple[int, LayerRule] | None] = []
    for index, raw in enumerate(raw_rules, start=1):
        try:
            rule = LayerRule.model_validate(raw)
        except ValidationError as error:
            problems.append(RuleProblem(rule=index, problem=_first_error(error)))
            rules.append(None)
            continue
        try:
            generator = registry.get(rule.generator)
        except UnknownGeneratorError as error:
            problems.append(RuleProblem(rule=index, problem=str(error)))
        else:
            # Parameters without the named groups: groups only fill in what matches.
            fields = generator.params_model.model_fields
            unknown = sorted(set(rule.params) - set(fields))
            if unknown:
                problems.append(
                    RuleProblem(rule=index, problem=f"unknown parameter(s): {', '.join(unknown)}")
                )
        rules.append((index, rule))

    matches = []
    for layer in list(dict.fromkeys(layers))[:MAX_LAYERS]:
        found = next(
            (
                (index, rule, params)
                for entry in rules
                if entry is not None
                for index, rule in [entry]
                if (params := rule.search(layer)) is not None
            ),
            None,
        )
        if found is None:
            matches.append(
                LayerMatch(layer=layer, rule=None, generator=None, params={}, problem=None)
            )
            continue
        index, rule, params = found
        problem = None
        try:
            registry.get(rule.generator).params_model.model_validate(params)
        except UnknownGeneratorError as error:
            problem = str(error)
        except ValidationError as error:
            problem = _first_error(error)
        matches.append(
            LayerMatch(
                layer=layer, rule=index, generator=rule.generator, params=params, problem=problem
            )
        )
    return RuleTestResult(problems=tuple(problems), layers=tuple(matches))
