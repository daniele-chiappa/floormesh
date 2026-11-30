import pickle

import pytest

from floormesh.core.phrases import MAX_VALUE, Phrase, Phrasebook, Warned, merged, phrase_of
from floormesh.mapping.generators import GeneratorContext
from floormesh.mapping.phrases import PHRASES

BOOK = Phrasebook(
    {
        "test.overlap": "zones {a} and {b} overlap ({area:.1f} m²)",
        "test.color": "invalid floor color {own!r}: using {color!r}",
        "test.lines": "{n} open line(s) ignored",
    }
)


def test_a_phrase_says_the_english_and_its_values() -> None:
    said = BOOK.say("test.overlap", a="a", b="b", area=10.04)

    assert said.text == "zones a and b overlap (10.0 m²)"
    assert said.phrase == Phrase(key="test.overlap", params={"a": "a", "b": "b", "area": 10.0})


def test_numbers_keep_the_decimals_their_english_writes() -> None:
    assert BOOK.digits() == {"test.overlap": {"area": 1}}
    assert BOOK.say("test.lines", n=3).phrase.params == {"n": 3}


def test_values_are_always_valid() -> None:
    """A phrase never stops what it describes: other values as Python writes them, long
    text cut."""
    said = BOOK.say("test.color", own=[1, 2], color="#" + "f" * 400)

    assert said.text.startswith("invalid floor color [1, 2]: using '#fff")
    assert said.phrase.params["own"] == "[1, 2]"
    assert len(str(said.phrase.params["color"])) == MAX_VALUE
    assert BOOK.say("test.lines", n=True).phrase.params == {"n": "True"}


def test_a_phrase_names_all_its_values_and_nothing_else() -> None:
    with pytest.raises(ValueError, match="names"):
        BOOK.say("test.overlap", a="a", b="b")
    with pytest.raises(ValueError, match="names"):
        BOOK.say("test.lines", n=1, m=2)


@pytest.mark.parametrize(
    "english", [{"Bad.key": "x"}, {"test.positional": "{0} lines"}, {"test.item": "{a[0]}"}]
)
def test_keys_and_values_are_named(english: dict[str, str]) -> None:
    with pytest.raises(ValueError, match=r"phrase key|is named"):
        Phrasebook(english)


def test_a_key_lives_in_one_phrasebook() -> None:
    with pytest.raises(ValueError, match="two phrasebooks"):
        merged((BOOK, Phrasebook({"test.lines": "lines"})))
    assert "test.lines" in merged((BOOK, Phrasebook({"test.other": "other"})))


def test_a_warning_carries_its_phrase_and_the_layer() -> None:
    context = GeneratorContext(floor="A1", layer="zone:x", used_ids=set())
    context.warn(BOOK.say("test.lines", n=2))
    context.warn("words of its own")

    first, second = context.warnings
    assert first == "layer 'zone:x': 2 open line(s) ignored"
    assert phrase_of(first) == Phrase(key="test.lines", params={"n": 2, "layer": "zone:x"})
    assert second == "layer 'zone:x': words of its own"
    assert phrase_of(second) is None
    assert phrase_of(f"A1: {first}") is None  # joined to other text, plain English again
    kept = pickle.loads(pickle.dumps(first))  # noqa: S301 -- through a build's process
    assert isinstance(kept, Warned)
    assert kept.phrase == phrase_of(first)


def test_the_registry_holds_the_checks_and_the_generators() -> None:
    assert "check.zonesOverlap" in PHRASES
    assert "warning.zone.openLines" in PHRASES


def test_a_phrase_holds_sentences_and_lists_of_them() -> None:
    one, two = BOOK.say("test.lines", n=1), BOOK.say("test.lines", n=2)
    book = Phrasebook({"test.why": "refused: {why}", "test.because": "because {it}"})

    listed = book.say("test.why", why=[one, two])
    assert listed.text == "refused: 1 open line(s) ignored; 2 open line(s) ignored"
    assert listed.phrase.params == {"why": [one.phrase, two.phrase]}
    inside = book.say("test.because", it=one)
    assert inside.text == "because 1 open line(s) ignored"
    assert inside.phrase.params == {"it": one.phrase}
    assert Phrase.model_validate_json(listed.phrase.model_dump_json()) == listed.phrase
