"""Sentences as a key and the values they name (ADR-0074): a client writes them in the
person's language, while the English beside them stays for agents, the API and logs.

A `Phrasebook` holds the English of its keys, as `str.format` templates: `say` gives the
English and the phrase at once, so the two never part. Numbers keep the decimals their
template writes (`{area:.1f}`), which clients read from `contracts/phrases.json` to write
the same number in another language.
"""

import re
import string
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Annotated, Final

from pydantic import Field, StringConstraints

from floormesh.core.model import ContractModel

MAX_VALUE: Final = 300
"""Characters of a value in a phrase: a title, an id, a note."""

KEY: Final = re.compile(r"^[a-z][a-zA-Z]*(\.[a-z][a-zA-Z]*)*$")

LIST: Final = "; "
"""What joins the sentences of a value that is a list of them, in English."""

PhraseKey = Annotated[str, StringConstraints(pattern=KEY.pattern, max_length=64)]
type PhraseValue = (
    Annotated[str, StringConstraints(max_length=MAX_VALUE)] | int | float | Phrase | list[Phrase]
)


class Phrase(ContractModel):
    """A sentence as a key and its values, for a client to write in the person's language
    (ADR-0074): the English beside it stays for agents and the API. Values are what the
    sentence names, as they are: titles, ids, names, notes, numbers; times as ISO 8601 in UTC
    (`…_at`), durations in minutes; a sentence inside it, or a list of them (joined by `; `
    in English)."""

    key: PhraseKey
    params: dict[str, PhraseValue] = Field(default_factory=dict)


class Warned(str):
    """A build warning's English that carries the phrase saying it, when the code that
    warned gave one (`GeneratorContext.warn` with what a phrasebook said). Joined to other
    text it is plain English again: a warning keeps its phrase only as it was given."""

    phrase: Phrase | None

    def __new__(cls, text: str, phrase: Phrase | None = None) -> "Warned":
        warned = super().__new__(cls, text)
        warned.phrase = phrase
        return warned


def phrase_of(text: str) -> Phrase | None:
    """The phrase a warning carries, if any."""
    return getattr(text, "phrase", None)


@dataclass(frozen=True, slots=True)
class Said:
    """A sentence said: its English, and the phrase a client writes in its own language."""

    text: str
    phrase: Phrase

    def warned(self) -> Warned:
        """As a build warning that carries its phrase."""
        return Warned(self.text, self.phrase)


def _sentences(value: object) -> list[Said] | None:
    """The sentences a value is, when it is a list of them."""
    if isinstance(value, (list, tuple)) and all(isinstance(v, Said) for v in value):
        return list(value)
    return None


def _english(value: object) -> object:
    """A value as the English writes it: a sentence by its text, a list of them joined."""
    if isinstance(value, Said):
        return value.text
    if (said := _sentences(value)) is not None:
        return LIST.join(s.text for s in said)
    return value


def _value(value: object, digits: int | None) -> PhraseValue:
    """A value as a phrase holds it: a number as it is (rounded as its template writes it),
    text cut to `MAX_VALUE`, a sentence as its phrase, anything else as Python writes it.
    Never invalid: a phrase must not stop what it describes."""
    if isinstance(value, Said):
        return value.phrase
    if (said := _sentences(value)) is not None:
        return [s.phrase for s in said]
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        value = repr(value)
    if isinstance(value, float) and digits is not None:
        return round(value, digits)
    if isinstance(value, str):
        return value[:MAX_VALUE]
    return value


class Phrasebook:
    """The English of some phrases, by key: `{name}` for a value, `{name!r}` for one quoted
    as Python writes it, `{area:.1f}` for a number written with one decimal."""

    def __init__(self, english: Mapping[str, str]) -> None:
        self.english: dict[str, str] = dict(english)
        self._fields: dict[str, dict[str, int | None]] = {}
        for key, template in self.english.items():
            if not KEY.match(key) or len(key) > 64:
                raise ValueError(f"not a phrase key: {key}")
            fields: dict[str, int | None] = {}
            for _, name, spec, _ in string.Formatter().parse(template):
                if name is None:
                    continue
                if not name.isidentifier():
                    raise ValueError(f"{key}: a value is named, not {name!r}")
                found = _DIGITS.match(spec or "")
                fields[name] = int(found[1]) if found else None
            self._fields[key] = fields

    def __contains__(self, key: str) -> bool:
        return key in self.english

    def say(self, key: str, /, **values: object) -> Said:
        """The English of `key` with `values`, and its phrase."""
        fields = self._fields[key]
        if set(values) != set(fields):
            raise ValueError(f"{key} names {sorted(fields)}, given {sorted(values)}")
        params = {name: _value(value, fields[name]) for name, value in values.items()}
        english = {name: _english(value) for name, value in values.items()}
        return Said(self.english[key].format(**english), Phrase(key=key, params=params))

    def names(self, key: str) -> frozenset[str]:
        """The values `key` names."""
        return frozenset(self._fields[key])

    def digits(self) -> dict[str, dict[str, int]]:
        """The decimals each key's numbers are written with, for clients."""
        return {
            key: {name: d for name, d in fields.items() if d is not None}
            for key, fields in self._fields.items()
            if any(d is not None for d in fields.values())
        }


_DIGITS: Final = re.compile(r"^\.(\d+)f$")


def merged(books: Iterable[Phrasebook]) -> Phrasebook:
    """Some phrasebooks as one; a key in two of them is an error."""
    english: dict[str, str] = {}
    for book in books:
        for key, template in book.english.items():
            if key in english:
                raise ValueError(f"phrase {key} is in two phrasebooks")
            english[key] = template
    return Phrasebook(english)
