"""The FloorMesh expression language: small, safe, never `eval`.

One language serves widget conditions (`when: "attributes.battery < 20"`) and
view filters (`where: "status != 'offline'"`). The full reference is in
`docs/expressions.md`. In short:

- literals: numbers, `'strings'` or `"strings"`, `true`, `false`, `null`, `[lists]`;
- paths into the context: `status`, `attributes.battery`, `attributes['lift-height']`,
  `tags[0]`; a missing key or index yields `null`;
- comparisons `== != < <= > >= in` and `not in`, which do not chain;
- boolean `and`, `or`, `not` with Python truthiness, and unary `-`.

Expressions are parsed once, when the configuration is loaded, into an
immutable syntax tree. Evaluation only looks up keys and indices in plain
JSON-like data (mappings, lists and scalars): it never touches Python attributes
and never calls functions. It is *total*: any expression that parses evaluates
without raising, whatever the context holds. Source length and nesting depth
are bounded, so evaluation cost is bounded too.
"""

import re
from collections import OrderedDict
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, NoReturn, Self, cast

from pydantic import AfterValidator, BaseModel, GetCoreSchemaHandler, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema, core_schema

from floormesh.core.entity import Entity
from floormesh.core.events import BaseEvent

MAX_SOURCE_LENGTH: Final = 2000
MAX_DEPTH: Final = 32


class ExpressionError(ValueError):
    """The expression is invalid; the message says where and why."""


# --- Syntax tree -------------------------------------------------------------

type Segment = str | int
type CompareOp = Literal["==", "!=", "<", "<=", ">", ">=", "in", "not in"]


@dataclass(frozen=True, slots=True)
class Constant:
    value: Any


@dataclass(frozen=True, slots=True)
class ListLiteral:
    items: tuple["Node", ...]


@dataclass(frozen=True, slots=True)
class Path:
    segments: tuple[Segment, ...]  # segments[0] is always the root identifier


@dataclass(frozen=True, slots=True)
class Not:
    operand: "Node"


@dataclass(frozen=True, slots=True)
class Negate:
    operand: "Node"


@dataclass(frozen=True, slots=True)
class BoolOp:
    op: Literal["and", "or"]
    operands: tuple["Node", ...]


@dataclass(frozen=True, slots=True)
class Compare:
    op: CompareOp
    left: "Node"
    right: "Node"


type Node = Constant | ListLiteral | Path | Not | Negate | BoolOp | Compare


# --- Tokenizer ---------------------------------------------------------------

_KEYWORDS: Final = frozenset({"and", "or", "not", "in", "true", "false", "null"})

_TOKEN_RE: Final = re.compile(
    r"""
    (?P<space>\s+)
  | (?P<number>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)
  | (?P<string>'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>==|!=|<=|>=|<|>|\(|\)|\[|\]|,|\.|-)
    """,
    re.VERBOSE,
)

# Frequent mistakes get a targeted hint instead of a generic error.
_HINTS: Final = {
    "&&": "use 'and'",
    "||": "use 'or'",
    "!": "use 'not'",
    "=": "use '==' to compare",
    "True": "use 'true'",
    "False": "use 'false'",
    "None": "use 'null'",
}

_ESCAPES: Final = {"\\": "\\", "'": "'", '"': '"', "n": "\n", "t": "\t"}


type _TokenKind = Literal["number", "string", "name", "keyword", "op", "end"]


@dataclass(frozen=True, slots=True)
class _Token:
    kind: _TokenKind
    text: str
    column: int  # 1-based, for error messages


def _tokenize(source: str) -> Iterator[_Token]:
    position = 0
    while position < len(source):
        match = _TOKEN_RE.match(source, position)
        if match is None:
            _fail_unexpected(source, position)
        group = match.lastgroup
        text = match.group()
        if group != "space":
            kind = "keyword" if group == "name" and text in _KEYWORDS else group
            yield _Token(cast(_TokenKind, kind), text, position + 1)
        position = match.end()
    yield _Token("end", "", len(source) + 1)


def _fail_unexpected(source: str, position: int) -> NoReturn:
    rest = source[position:]
    for mistake in ("&&", "||", "!", "="):
        if rest.startswith(mistake):
            raise _error(f"unexpected {mistake!r} ({_HINTS[mistake]})", position + 1)
    if rest[0] in "'\"":
        raise _error("unterminated string", position + 1)
    raise _error(f"unexpected character {rest[0]!r}", position + 1)


def _error(message: str, column: int) -> ExpressionError:
    return ExpressionError(f"{message} at column {column}")


def _unquote(text: str, column: int) -> str:
    body = text[1:-1]
    result: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\":
            escaped = body[index + 1]  # the tokenizer guarantees a following char
            if escaped not in _ESCAPES:
                raise _error(f"unknown escape '\\{escaped}' in string", column + index + 1)
            result.append(_ESCAPES[escaped])
            index += 2
        else:
            result.append(char)
            index += 1
    return "".join(result)


# --- Parser ------------------------------------------------------------------
#
#   expression := or
#   or         := and ("or" and)*
#   and        := not ("and" not)*
#   not        := "not" not | comparison
#   comparison := unary (compare_op unary)?          -- comparisons do not chain
#   unary      := "-" unary | primary
#   primary    := literal | list | path | "(" expression ")"
#   path       := name ("." name | "[" (string | number) "]")*


class _Parser:
    def __init__(self, source: str) -> None:
        self._tokens = list(_tokenize(source))
        self._index = 0
        self._depth = 0

    @property
    def _current(self) -> _Token:
        return self._tokens[self._index]

    def _advance(self) -> _Token:
        token = self._current
        self._index += 1
        return token

    def _at(self, kind: str, text: str | None = None) -> bool:
        token = self._current
        return token.kind == kind and (text is None or token.text == text)

    def _expect(self, kind: str, text: str) -> None:
        if not self._at(kind, text):
            raise self._unexpected(f"expected {text!r}")
        self._advance()

    def _unexpected(self, expectation: str) -> ExpressionError:
        token = self._current
        if token.kind == "end":
            return _error(f"unexpected end of expression, {expectation}", token.column)
        hint = _HINTS.get(token.text)
        detail = f" ({hint})" if hint else ""
        return _error(f"unexpected {token.text!r}{detail}, {expectation}", token.column)

    def _nested(self) -> None:
        self._depth += 1
        if self._depth > MAX_DEPTH:
            raise _error(f"expression nested deeper than {MAX_DEPTH} levels", self._current.column)

    def parse(self) -> Node:
        if self._at("end"):
            raise _error("empty expression", 1)
        node = self._or()
        if not self._at("end"):
            raise self._unexpected("expected an operator or the end of the expression")
        return node

    def _or(self) -> Node:
        return self._bool_op("or", self._and)

    def _and(self) -> Node:
        return self._bool_op("and", self._not)

    def _bool_op(self, op: Literal["and", "or"], operand: Callable[[], Node]) -> Node:
        operands = [operand()]
        while self._at("keyword", op):
            self._advance()
            operands.append(operand())
        return operands[0] if len(operands) == 1 else BoolOp(op, tuple(operands))

    def _not(self) -> Node:
        if self._at("keyword", "not"):
            self._advance()
            self._nested()
            node = Not(self._not())
            self._depth -= 1
            return node
        return self._comparison()

    def _comparison(self) -> Node:
        left = self._unary()
        op = self._compare_op()
        if op is None:
            return left
        node = Compare(op, left, self._unary())
        if self._compare_op(peek=True) is not None:
            raise self._unexpected("comparisons cannot be chained: combine them with 'and'")
        return node

    def _compare_op(self, *, peek: bool = False) -> CompareOp | None:
        token = self._current
        op: CompareOp | None = None
        width = 1
        if token.kind == "op" and token.text in ("==", "!=", "<", "<=", ">", ">="):
            op = cast(CompareOp, token.text)
        elif token.kind == "keyword" and token.text == "in":
            op = "in"
        elif token.kind == "keyword" and token.text == "not":
            following = self._tokens[self._index + 1]
            if following.kind == "keyword" and following.text == "in":
                op, width = "not in", 2
        if op is not None and not peek:
            self._index += width
        return op

    def _unary(self) -> Node:
        if self._at("op", "-"):
            self._advance()
            self._nested()
            node = Negate(self._unary())
            self._depth -= 1
            return node
        return self._primary()

    def _primary(self) -> Node:
        token = self._current
        if token.kind == "number":
            self._advance()
            return Constant(_number(token.text))
        if token.kind == "string":
            self._advance()
            return Constant(_unquote(token.text, token.column))
        if token.kind == "keyword" and token.text in ("true", "false", "null"):
            self._advance()
            return Constant({"true": True, "false": False, "null": None}[token.text])
        if token.kind == "name":
            if token.text in ("True", "False", "None"):
                raise self._unexpected("expected a value")
            return self._path()
        if self._at("op", "("):
            self._advance()
            self._nested()
            node = self._or()
            self._depth -= 1
            self._expect("op", ")")
            return node
        if self._at("op", "["):
            return self._list()
        raise self._unexpected("expected a value")

    def _list(self) -> Node:
        self._advance()  # "["
        self._nested()
        items: list[Node] = []
        while not self._at("op", "]"):
            items.append(self._or())
            if not self._at("op", ","):
                break
            self._advance()
        self._expect("op", "]")
        self._depth -= 1
        return ListLiteral(tuple(items))

    def _path(self) -> Node:
        segments: list[Segment] = [self._advance().text]
        while True:
            if self._at("op", "."):
                self._advance()
                token = self._current
                if token.kind == "keyword":
                    raise _error(
                        f"{token.text!r} is a keyword: write [{token.text!r}] instead",
                        token.column,
                    )
                if token.kind != "name":
                    raise self._unexpected("expected a field name after '.'")
                segments.append(self._advance().text)
            elif self._at("op", "["):
                self._advance()
                token = self._current
                if token.kind == "string":
                    segments.append(_unquote(token.text, token.column))
                elif token.kind == "number" and token.text.isdigit():
                    segments.append(int(token.text))
                else:
                    raise self._unexpected("expected a quoted key or a list index")
                self._advance()
                self._expect("op", "]")
            else:
                return Path(tuple(segments))


def _number(text: str) -> int | float:
    return float(text) if any(c in text for c in ".eE") else int(text)


# --- Evaluation --------------------------------------------------------------

_SCALARS: Final = frozenset({str, int, float, bool, type(None)})


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _equal(left: Any, right: Any) -> bool:
    """JSON equality: no coercion, and booleans are not numbers."""
    if type(left) is type(right) and type(left) in _SCALARS:
        return bool(left == right)  # the usual case, quickly: two strings, two numbers
    if _is_number(left) and _is_number(right):
        return bool(left == right)
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, str) or isinstance(right, str):
        return type(left) is type(right) and left == right
    if left is None or right is None:
        return left is right
    if _is_sequence(left) and _is_sequence(right):
        return len(left) == len(right) and all(map(_equal, left, right))
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        return left.keys() == right.keys() and all(_equal(left[k], right[k]) for k in left)
    return False


def _is_sequence(value: Any) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, str | bytes)


def _ordered(op: str, left: Any, right: Any) -> bool:
    """Order numbers with numbers and strings with strings; anything else is false."""
    comparable = (_is_number(left) and _is_number(right)) or (
        isinstance(left, str) and isinstance(right, str)
    )
    if not comparable:
        return False
    match op:
        case "<":
            return bool(left < right)
        case "<=":
            return bool(left <= right)
        case ">":
            return bool(left > right)
        case _:
            return bool(left >= right)


def _contains(container: Any, item: Any) -> bool:
    if isinstance(container, str):
        return isinstance(item, str) and item in container
    if _is_sequence(container):
        return any(_equal(item, element) for element in container)
    if isinstance(container, Mapping):
        return isinstance(item, str) and item in container
    return False


def _lookup(context: Mapping[str, Any], segments: tuple[Segment, ...]) -> Any:
    value: Any = context
    for segment in segments:
        if isinstance(segment, str) and (type(value) is dict or isinstance(value, Mapping)):
            value = value.get(segment)
        elif isinstance(segment, int) and _is_sequence(value):
            value = value[segment] if segment < len(value) else None
        else:
            return None
    return value


type _Compiled = Callable[[Mapping[str, Any]], Any]


def _compile(node: Node) -> _Compiled:
    """The node as a function of the context, built once: evaluating it then walks no
    tree (rules, widgets and views evaluate the same expressions over and over)."""
    match node:
        case Constant(value):
            return lambda context: value
        case Path(segments):
            return lambda context: _lookup(context, segments)
        case ListLiteral(items):
            parts = tuple(map(_compile, items))
            return lambda context: [part(context) for part in parts]
        case Not(operand):
            inner = _compile(operand)
            return lambda context: not inner(context)
        case Negate(operand):
            inner = _compile(operand)

            def negate(context: Mapping[str, Any]) -> Any:
                value = inner(context)
                return -value if _is_number(value) else None

            return negate
        case BoolOp("and", operands):
            parts = tuple(map(_compile, operands))
            return lambda context: all(part(context) for part in parts)
        case BoolOp(_, operands):
            parts = tuple(map(_compile, operands))
            return lambda context: any(part(context) for part in parts)
        case Compare(op, left, right):
            return _compare(op, _compile(left), _compile(right))
    raise AssertionError(f"unknown node {node!r}")  # pragma: no cover


def _compare(op: CompareOp, lhs: _Compiled, rhs: _Compiled) -> _Compiled:
    match op:
        case "==":
            return lambda context: _equal(lhs(context), rhs(context))
        case "!=":
            return lambda context: not _equal(lhs(context), rhs(context))
        case "in":
            return lambda context: _contains(rhs(context), lhs(context))
        case "not in":
            return lambda context: not _contains(rhs(context), lhs(context))
        case _:
            return lambda context: _ordered(op, lhs(context), rhs(context))


def _paths(node: Node) -> Iterator[tuple[Segment, ...]]:
    match node:
        case Path(segments):
            yield segments
        case ListLiteral(items) | BoolOp(_, items):
            for item in items:
                yield from _paths(item)
        case Not(operand) | Negate(operand):
            yield from _paths(operand)
        case Compare(_, left, right):
            yield from _paths(left)
            yield from _paths(right)


def same(left: Any, right: Any) -> bool:
    """Whether two values are the same to expressions (JSON equality, no coercion)."""
    return _equal(left, right)


# --- Public API --------------------------------------------------------------


class Expression:
    """A parsed expression. Immutable; compares and hashes by its source text."""

    __slots__ = ("_run", "_tree", "paths", "roots", "source")

    source: str
    roots: frozenset[str]
    """Root names the expression reads, e.g. `{"status", "attributes"}`."""

    paths: frozenset[tuple[Segment, ...]]
    """The paths it reads, e.g. `{("attributes", "battery")}`."""

    def __init__(self, source: str) -> None:
        if len(source) > MAX_SOURCE_LENGTH:
            raise ExpressionError(f"expression longer than {MAX_SOURCE_LENGTH} characters")
        self._tree = _Parser(source).parse()
        self._run = _compile(self._tree)
        self.source = source
        self.paths = frozenset(_paths(self._tree))
        self.roots = frozenset(str(path[0]) for path in self.paths)

    def evaluate(self, context: Mapping[str, Any]) -> Any:
        """Return the value of the expression in `context` (JSON-like data)."""
        return self._run(context)

    def matches(self, context: Mapping[str, Any]) -> bool:
        """Evaluate as a condition, with Python truthiness."""
        return bool(self.evaluate(context))

    def require_roots(self, allowed: Collection[str]) -> Self:
        """Reject references to unknown roots, which are almost always typos."""
        unknown = self.roots - set(allowed)
        if unknown:
            raise ExpressionError(
                f"unknown name(s) {', '.join(sorted(unknown))}; "
                f"available: {', '.join(sorted(allowed))}"
            )
        return self

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Expression) and other.source == self.source

    def __hash__(self) -> int:
        return hash(self.source)

    def __repr__(self) -> str:
        return f"Expression({self.source!r})"

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        from_str = core_schema.no_info_after_validator_function(cls, core_schema.str_schema())
        return core_schema.json_or_python_schema(
            json_schema=from_str,
            python_schema=core_schema.union_schema([core_schema.is_instance_schema(cls), from_str]),
            serialization=core_schema.plain_serializer_function_ser_schema(
                lambda expression: expression.source
            ),
        )

    @classmethod
    def __get_pydantic_json_schema__(
        cls, schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return {
            "type": "string",
            "maxLength": MAX_SOURCE_LENGTH,
            "description": "Condition in the FloorMesh expression language (docs/expressions.md).",
        }


def allowed_roots(*roots: str) -> AfterValidator:
    """Pydantic validator restricting an `Expression` field to the given root names."""
    allowed = frozenset(roots)

    def check(expression: Expression) -> Expression:
        return expression.require_roots(allowed)

    return AfterValidator(check)


ENTITY_ROOTS: Final = frozenset(Entity.model_fields)
"""Names an expression evaluated against an entity can read."""


VIEWS_KEPT: Final = 4096
"""JSON views kept, for the objects seen last."""


class JsonViews:
    """JSON views of immutable models, made once per object (DL3).

    An update makes a new entity, which widgets, views, alarm rules, metrics and
    connectors all read: its view is made the first time one of them asks, and the
    others get the same. The views of the last `size` objects are kept, each with its
    object, so that an id is not reused while its view is kept. A view is shared:
    read it, never change it.
    """

    def __init__(self, make: Callable[[Any], dict[str, Any]], size: int = VIEWS_KEPT) -> None:
        self._make = make
        self._size = size
        self._made: OrderedDict[int, tuple[object, dict[str, Any]]] = OrderedDict()

    def of(self, model: BaseModel) -> Mapping[str, Any]:
        made = self._made.get(id(model))
        if made is not None and made[0] is model:
            return made[1]
        view = self._make(model)
        self._made[id(model)] = (model, view)
        if len(self._made) > self._size:
            self._made.popitem(last=False)
        return view


def _entity_view(entity: Entity) -> dict[str, Any]:
    return entity.model_dump(mode="json")


def _event_view(event: BaseEvent) -> dict[str, Any]:
    """As `event.model_dump(mode="json")`, with the views of its entities already made."""
    entities = {
        name: value
        for name in type(event).model_fields
        if isinstance(value := getattr(event, name), Entity)
    }
    if not entities:
        return event.model_dump(mode="json")
    view = event.model_dump(mode="json", exclude=set(entities))
    return {
        name: _ENTITIES.of(entities[name]) if name in entities else view[name]
        for name in type(event).model_fields
        if name in entities or name in view
    }


_ENTITIES: Final = JsonViews(_entity_view)
_EVENTS: Final = JsonViews(_event_view, size=256)


def entity_context(entity: Entity) -> Mapping[str, Any]:
    """JSON view of an entity, as seen by expressions: made once per update and shared
    (`JsonViews`), so never changed by its readers."""
    return _ENTITIES.of(entity)


def event_context(event: BaseEvent) -> Mapping[str, Any]:
    """JSON view of an event, as seen by conditions and templates: its entities are the
    views `entity_context` gives. Shared too."""
    return _EVENTS.of(event)
