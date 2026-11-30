import contextlib
import math
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Annotated, Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from floormesh.core.entity import Entity, Position
from floormesh.core.expressions import (
    ENTITY_ROOTS,
    MAX_DEPTH,
    MAX_SOURCE_LENGTH,
    Expression,
    ExpressionError,
    allowed_roots,
    entity_context,
)

T0 = datetime(2026, 9, 26, 12, 0, tzinfo=UTC)

CONTEXT: dict[str, Any] = {
    "status": "error",
    "kind": "agv",
    "attributes": {"battery": 15, "load": True, "lift-height": 0.4, "in": "keyword key"},
    "tags": ["line-3", "night"],
    "event": {"zone": {"type": "danger", "id": "z1"}},
    "empty": None,
}


def ev(source: str, context: dict[str, Any] | None = None) -> Any:
    return Expression(source).evaluate(CONTEXT if context is None else context)


class TestSpecExamples:
    def agv(self, **attributes: Any) -> Mapping[str, Any]:
        entity = Entity(
            id="agv-07",
            kind="agv",
            source="sim",
            status=attributes.pop("status", "idle"),
            position=Position(x=1, y=2, floor="A1", ts_source=T0, ts_received=T0),
            attributes=attributes,
        )
        return entity_context(entity)

    def test_error_state(self) -> None:
        condition = Expression("status == 'error'")

        assert condition.matches(self.agv(status="error"))
        assert not condition.matches(self.agv(status="idle"))

    def test_low_battery_state(self) -> None:
        condition = Expression("attributes.battery < 20")

        assert condition.matches(self.agv(battery=19.5))
        assert not condition.matches(self.agv(battery=20))
        assert not condition.matches(self.agv())  # unknown battery is not low

    def test_loaded_state(self) -> None:
        condition = Expression("attributes.load == true")

        assert condition.matches(self.agv(load=True))
        assert not condition.matches(self.agv(load=1))  # booleans are not numbers

    def test_danger_zone_event(self) -> None:
        condition = Expression("event.zone.type == 'danger'")

        assert condition.matches({"event": {"zone": {"type": "danger"}}})
        assert not condition.matches({"event": {"zone": {"type": "picking"}}})

    def test_view_filter_keeps_entities_without_status(self) -> None:
        condition = Expression("status != 'offline'")

        assert not condition.matches(self.agv(status="offline"))
        assert condition.matches({"status": None})

    def test_entity_roots_are_the_entity_fields(self) -> None:
        fields = {
            *("id", "kind", "source", "position", "status", "attributes", "tags", "parent"),
            "metrics",
            "alarm",
            "presence",
            "values",
        }
        assert fields == ENTITY_ROOTS
        assert Expression("position.floor == 'A1'").matches(self.agv())


class TestLiterals:
    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ("42", 42),
            ("4.5", 4.5),
            ("1e3", 1000.0),
            ("2.5E-1", 0.25),
            ("-3", -3),
            ("- -3", 3),
            ("'single'", "single"),
            ('"double"', "double"),
            (r"'it\'s'", "it's"),
            (r"'tab\tnew\nline\\'", "tab\tnew\nline\\"),
            ("true", True),
            ("false", False),
            ("null", None),
            ("[1, 'a', [true]]", [1, "a", [True]]),
            ("[]", []),
            ("[1, 2,]", [1, 2]),
        ],
    )
    def test_values(self, source: str, expected: Any) -> None:
        assert ev(source) == expected

    def test_negating_a_non_number_is_null(self) -> None:
        assert ev("-status") is None


class TestPaths:
    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ("status", "error"),
            ("attributes.battery", 15),
            ("attributes['lift-height']", 0.4),
            ('attributes["in"]', "keyword key"),
            ("event.zone.type", "danger"),
            ("tags[1]", "night"),
            ("tags[5]", None),
            ("missing", None),
            ("attributes.missing.deeper", None),
            ("status.length", None),
            ("tags.first", None),
            ("attributes[0]", None),
            ("empty.anything", None),
        ],
    )
    def test_lookup(self, source: str, expected: Any) -> None:
        assert ev(source) == expected

    def test_python_attributes_are_never_reachable(self) -> None:
        # Only mapping keys and list indices are looked up: dunder names are just keys.
        assert ev("attributes.__class__") is None
        assert ev("thing.__dict__", {"thing": object()}) is None
        assert ev("thing.real", {"thing": 3}) is None


class TestComparisons:
    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ("20 == 20.0", True),
            ("1 == true", False),
            ("0 == false", False),
            ("'1' == 1", False),
            ("null == null", True),
            ("empty == null", True),
            ("missing == null", True),
            ("[1, [2]] == [1.0, [2]]", True),
            ("[1, 2] == [2, 1]", False),
            ("event.zone == event.zone", True),
            ("'b' > 'a'", True),
            ("'2026-09-26T12:00:00Z' < '2026-09-26T13:00:00Z'", True),
            ("attributes.battery >= 15", True),
            ("attributes.battery <= 14.9", False),
            ("null < 1", False),
            ("null >= 1", False),
            ("'a' < 1", False),
            ("true > false", False),
            ("'line-3' in tags", True),
            ("'line-4' not in tags", True),
            ("'err' in status", True),
            ("'battery' in attributes", True),
            ("1 in [1.0, 2]", True),
            ("true in [1]", False),
            ("1 in 12", False),
            ("1 in status", False),
        ],
    )
    def test_semantics(self, source: str, expected: bool) -> None:
        assert ev(source) is expected

    def test_comparisons_do_not_chain(self) -> None:
        with pytest.raises(ExpressionError, match="cannot be chained"):
            Expression("1 < attributes.battery < 20")


class TestBooleanLogic:
    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ("true and false", False),
            ("true or false", True),
            ("not false", True),
            ("not not true", True),
            ("false or true and false", False),  # and binds tighter than or
            ("(false or true) and true", True),
            ("not status == 'idle'", True),  # not applies to the whole comparison
            ("not 'x' in tags", True),
            ("attributes.load and status == 'error'", True),
            ("attributes.battery and missing", False),  # Python truthiness
            ("0 or '' or [] or null", False),
        ],
    )
    def test_evaluation(self, source: str, expected: bool) -> None:
        assert bool(ev(source)) is expected

    def test_operands_are_short_circuited(self) -> None:
        # Evaluation is total anyway; short-circuiting keeps it cheap.
        assert ev("false and missing.x > 1") is False


class TestSyntaxErrors:
    @pytest.mark.parametrize(
        ("source", "message"),
        [
            ("", "empty expression"),
            ("   ", "empty expression"),
            ("status == 'error' && true", r"'&&' \(use 'and'\) at column 19"),
            ("a || b", r"use 'or'"),
            ("!a", r"use 'not'"),
            ("status = 'error'", r"use '=='"),
            ("attributes.load == True", r"use 'true'"),
            ("status == None", r"use 'null'"),
            ("status == 'error", "unterminated string at column 11"),
            ("status == $x", "unexpected character '\\$'"),
            ("status 'error'", "expected an operator or the end"),
            ("(status == 'error'", r"expected '\)'"),
            ("status ==", "unexpected end of expression"),
            ("attributes.in == 1", r"'in' is a keyword: write \['in'\]"),
            ("attributes.", "expected a field name"),
            ("tags[-1]", "expected a quoted key or a list index"),
            ("tags[1.5]", "expected a quoted key or a list index"),
            ("[1, 2", "expected ']'"),
            (r"'bad \q escape'", r"unknown escape '\\q'"),
            ("len(tags) > 1", "unexpected '\\('"),
            ("__import__('os')", "unexpected '\\('"),
        ],
    )
    def test_messages(self, source: str, message: str) -> None:
        with pytest.raises(ExpressionError, match=message):
            Expression(source)

    def test_source_length_is_bounded(self) -> None:
        with pytest.raises(ExpressionError, match="longer than"):
            Expression("1" * (MAX_SOURCE_LENGTH + 1))

    @pytest.mark.parametrize("template", ["({})", "not {}", "-{}", "[{}]"])
    def test_nesting_depth_is_bounded(self, template: str) -> None:
        source = "1"
        for _ in range(MAX_DEPTH + 1):
            source = template.format(source)

        with pytest.raises(ExpressionError, match="nested deeper than"):
            Expression(source)

    def test_nesting_up_to_the_limit_is_fine(self) -> None:
        assert Expression("(" * MAX_DEPTH + "1" + ")" * MAX_DEPTH).evaluate({}) == 1


class TestExpressionObject:
    def test_roots_lists_the_names_read(self) -> None:
        expression = Expression("status == 'x' and (attributes.b > 1 or 'a' in [tags[0], id])")

        assert expression.roots == {"status", "attributes", "tags", "id"}

    def test_require_roots_catches_typos(self) -> None:
        with pytest.raises(ExpressionError, match=r"unknown name.*stauts.*available: .*status"):
            Expression("stauts == 'error'").require_roots(ENTITY_ROOTS)

    def test_equality_and_hash_follow_the_source(self) -> None:
        assert Expression("a == 1") == Expression("a == 1")
        assert len({Expression("a == 1"), Expression("a == 1")}) == 1
        assert Expression("a == 1") != Expression("a==1")
        assert repr(Expression("a")) == "Expression('a')"


class Rule(BaseModel):
    when: Annotated[Expression, allowed_roots(*ENTITY_ROOTS)]


class TestPydanticIntegration:
    def test_parses_from_strings_and_serializes_back(self) -> None:
        rule = Rule.model_validate({"when": "attributes.battery < 20"})

        assert rule.when.matches({"attributes": {"battery": 5}})
        assert rule.model_dump() == {"when": "attributes.battery < 20"}
        assert Rule.model_validate_json(rule.model_dump_json()) == rule

    def test_accepts_parsed_expressions(self) -> None:
        assert Rule(when=Expression("status == 'x'")).when.source == "status == 'x'"

    def test_syntax_errors_are_validation_errors(self) -> None:
        with pytest.raises(ValidationError, match="use 'and'"):
            Rule.model_validate({"when": "status == 'x' && true"})

    def test_unknown_roots_are_validation_errors(self) -> None:
        with pytest.raises(ValidationError, match=r"unknown name.*event"):
            Rule.model_validate({"when": "event.zone.type == 'danger'"})

    def test_json_schema_is_a_bounded_string(self) -> None:
        schema = Rule.model_json_schema()["properties"]["when"]

        assert schema["type"] == "string"
        assert schema["maxLength"] == MAX_SOURCE_LENGTH


# --- Hostile input -------------------------------------------------------------

_ALPHABET = st.sampled_from(
    [
        *"abcxyz_019 .,'\"()[]=!<>-&|\\$#\n",
        *["and ", "or ", "not ", "in ", "true", "false", "null", "status", "attributes"],
    ]
)
json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=3),
    lambda children: (
        st.lists(children, max_size=3)
        | st.dictionaries(st.sampled_from(["x", "k", "0"]), children, max_size=3)
    ),
    max_leaves=6,
)
contexts = st.dictionaries(st.sampled_from(["status", "attributes", "a", "tags"]), json_values)

_ATOMS = st.sampled_from(
    [
        "status",
        "attributes.x",
        "a.k[0]",
        "tags[1]",
        "a['0']",
        "1",
        "-2.5",
        "1e999",
        "'s'",
        "true",
        "null",
        "[1, 'x', null]",
    ]
)
_COMPARE = st.sampled_from(["==", "!=", "<", "<=", ">", ">=", "in", "not in"])


def _binary(inner: st.SearchStrategy[str], ops: st.SearchStrategy[str]) -> st.SearchStrategy[str]:
    return st.tuples(inner, ops, inner).map(lambda t: f"({t[0]} {t[1]} {t[2]})")


grammatical = st.recursive(
    _ATOMS,
    lambda inner: (
        _binary(inner, _COMPARE)
        | _binary(inner, st.sampled_from(["and", "or"]))
        | inner.map(lambda e: f"(not {e})")  # `not` is not a comparison operand, like Python
        | inner.map(lambda e: f"-({e})")  # unary minus binds tighter than `not`, like Python
        | st.lists(inner, max_size=3).map(lambda items: f"[{', '.join(items)}]")
    ),
    max_leaves=8,
)


@given(st.lists(_ALPHABET, max_size=40).map("".join))
def test_arbitrary_input_either_parses_or_raises_expression_error(source: str) -> None:
    with contextlib.suppress(ExpressionError):
        Expression(source)


@given(grammatical, contexts)
def test_grammatical_expressions_parse_and_evaluate_without_raising(
    source: str, context: dict[str, Any]
) -> None:
    Expression(source).evaluate(context)


def test_huge_numbers_do_not_break_evaluation() -> None:
    assert Expression("1e999 > 1").evaluate({}) is True
    assert math.isinf(Expression("1e999").evaluate({}))
