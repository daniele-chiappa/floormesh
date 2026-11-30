"""A connector instance as written, and the config its connector gets (ADR 0032).

An instance is stored as written: its secrets are references, and its strings may
read the environment. Both are resolved in one place, `build_config`, when the
connector is built:

- `${NAME}` and `${NAME:-default}` in any string of `config` read the environment
  (`floormesh.connectors.envsubst`);
- a secret field (`SecretStr` in the type's config model) must hold a reference:
  `env:NAME`, `file:/path` or `${NAME}`, read then. A literal is refused, by
  `check_definition`, naming the field and not the value.

Validation errors are described without the values they were about: they may be
secrets.
"""

import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, Field, SecretStr, ValidationError

from floormesh.connectors.envsubst import MissingVariablesError, substitute
from floormesh.connectors.registry import ConnectorRegistry, UnknownConnectorTypeError
from floormesh.core.model import ContractModel

REFERENCE: Final = re.compile(
    r"^(?:env:(?P<env>[A-Za-z_][A-Za-z0-9_]*)|file:(?P<file>/.+)|\$\{(?P<var>[A-Za-z_][A-Za-z0-9_]*)\})$"
)
"""What a secret field may hold: where to read the secret, not the secret."""

type FieldPath = tuple[str | int, ...]


class ConfigProblem(ContractModel):
    """What stops a definition, and where, for a form to say it beside its field in the
    person's language. `path` leads into the definition (`config`, `subscriptions`, `0`);
    `type` is pydantic's kind of error (`missing`, `too_short`, `value_error`...) or one of
    the definitions' own (`type_unknown`, `variables_missing`, `secret_literal`,
    `environment_missing`, `file_unreadable`, `id_reserved`); `params` are its values
    (pydantic's context: never the input, which may be a secret); `message` is its English,
    for a client that does not know the type."""

    path: tuple[str | int, ...] = ()
    type: str
    params: dict[str, str | int | float] = Field(default_factory=dict)
    message: str


class DefinitionError(ValueError):
    """An instance cannot be built as written; `problems` says every reason, and `issues`
    says each where it is."""

    def __init__(self, problems: list[str], issues: list[ConfigProblem] | None = None) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems
        self.issues = (
            issues
            if issues is not None
            else [ConfigProblem(path=("config",), type="invalid", message=p) for p in problems]
        )


def describe(error: ValidationError) -> list[str]:
    """Validation problems without the input they were about (a secret, maybe)."""
    return [
        f"{'.'.join(str(part) for part in e['loc']) or 'config'}: {e['msg']}"
        for e in error.errors(include_input=False, include_url=False, include_context=False)
    ]


def issues_of(error: ValidationError, prefix: FieldPath = ("config",)) -> list[ConfigProblem]:
    """Validation problems where they are, under `prefix`, without the input they were
    about; a validator's own words without pydantic's `Value error, `."""
    return [
        ConfigProblem(
            path=(*prefix, *e["loc"]),
            type=e["type"],
            params={
                key: value
                for key, value in (e.get("ctx") or {}).items()
                if isinstance(value, str | int | float) and not isinstance(value, bool)
            },
            message=e["msg"].removeprefix("Value error, "),
        )
        for e in error.errors(include_input=False, include_url=False)
    ]


def _failed(error: ValidationError) -> DefinitionError:
    return DefinitionError(describe(error), issues_of(error))


def build_config(
    type_name: str,
    config: Mapping[str, Any],
    registry: ConnectorRegistry,
    environ: Mapping[str, str],
) -> BaseModel:
    """The config the connector gets: validated, the environment read, the secrets'
    references resolved. `DefinitionError` with every problem otherwise."""
    try:
        model = registry.get(type_name).config_model
    except UnknownConnectorTypeError as error:
        problem = ConfigProblem(
            path=("type",), type="type_unknown", params={"type": type_name}, message=str(error)
        )
        raise DefinitionError([str(error)], [problem]) from None
    try:
        substituted = substitute(dict(config), environ)
    except MissingVariablesError as error:
        names = ", ".join(error.names)
        problem = ConfigProblem(
            path=("config",), type="variables_missing", params={"names": names},
            message=str(error),
        )  # fmt: skip
        raise DefinitionError([str(error)], [problem]) from None
    # Validated a first time to learn where the secrets are (a reference is a string
    # like any other to a SecretStr), then with the secrets read.
    first = _validate(model, substituted)
    issues: list[ConfigProblem] = []

    def refuse(path: FieldPath, kind: str, message: str, **params: str) -> None:
        issues.append(
            ConfigProblem(path=("config", *path), type=kind, params=dict(params), message=message)
        )

    for path in secret_paths(first):
        written = _at(config, path)
        if not isinstance(written, str):
            continue
        match = REFERENCE.match(written)
        if match is None:
            refuse(path, "secret_literal", _literal(path))
        elif match["env"] is not None:
            if match["env"] in environ:
                _put(substituted, path, environ[match["env"]])
            else:
                refuse(
                    path, "environment_missing",
                    f"{_dotted(path)}: environment variable {match['env']} not set",
                    name=match["env"],
                )  # fmt: skip
        elif match["file"] is not None:
            try:
                secret = Path(match["file"]).read_text(encoding="utf-8").rstrip("\r\n")
            except OSError as error:
                reason = error.strerror or str(error)
                refuse(
                    path, "file_unreadable", f"{_dotted(path)}: {match['file']}: {reason}",
                    file=match["file"], reason=reason,
                )  # fmt: skip
            else:
                _put(substituted, path, secret)
    if issues:
        raise DefinitionError([i.message for i in issues], issues)
    return _validate(model, substituted)


def check_definition(
    type_name: str,
    config: Mapping[str, Any],
    registry: ConnectorRegistry,
    environ: Mapping[str, str],
) -> list[str]:
    """What stops the instance from being built (`[]`: nothing)."""
    try:
        build_config(type_name, config, registry, environ)
    except DefinitionError as error:
        return error.problems
    return []


def check_problems(
    type_name: str,
    config: Mapping[str, Any],
    registry: ConnectorRegistry,
    environ: Mapping[str, str],
) -> tuple[list[str], list[ConfigProblem]]:
    """What stops the instance from being built, as `check_definition` says it and each
    where it is (`[]`: nothing)."""
    try:
        build_config(type_name, config, registry, environ)
    except DefinitionError as error:
        return error.problems, error.issues
    return [], []


def secret_paths(model: BaseModel, prefix: FieldPath = ()) -> Iterator[FieldPath]:
    """Where a validated config holds secrets (`SecretStr`), as paths into `config`."""
    for name, field in type(model).model_fields.items():
        value = getattr(model, name)
        yield from _secrets_in(value, (*prefix, field.alias or name))


def _secrets_in(value: Any, path: FieldPath) -> Iterator[FieldPath]:
    if isinstance(value, SecretStr):
        yield path
    elif isinstance(value, BaseModel):
        yield from secret_paths(value, path)
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            yield from _secrets_in(item, (*path, index))
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _secrets_in(item, (*path, key))


def _validate(model: type[BaseModel], data: Any) -> BaseModel:
    try:
        return model.model_validate(data)
    except ValidationError as error:
        raise _failed(error) from None


def _at(data: Any, path: FieldPath) -> Any:
    for part in path:
        try:
            data = data[part]
        except (KeyError, IndexError, TypeError):
            return None
    return data


def _put(data: Any, path: FieldPath, value: str) -> None:
    for part in path[:-1]:
        data = data[part]
    data[path[-1]] = value


def _dotted(path: FieldPath) -> str:
    return ".".join(str(part) for part in path)


def _literal(path: FieldPath) -> str:
    return (
        f"{_dotted(path)} is a secret: write where to read it (env:NAME, file:/run/secrets/"
        "name or ${NAME}), not the secret itself"
    )
