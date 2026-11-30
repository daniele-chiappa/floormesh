"""Regular expressions from manifests (layer rules, `blocks_as_points`), run by RE2.

Editors write them, and a pattern that backtracks (`(a+)+$` on a long layer name)
could hold a build for minutes. RE2 runs in time linear in the text, at the cost of
backreferences and lookaround: a pattern that needs them is refused, saying why.
Named groups (`(?P<type>…)`) and inline flags (`(?i)`) work as in Python; `\\w`, `\\d`
and `\\s` are ASCII only.
"""

import functools
from typing import Protocol, cast

import re2  # type: ignore[import-untyped]

_OPTIONS = re2.Options()
_OPTIONS.log_errors = False  # the error is ours to report, not RE2's to log


class PatternError(ValueError):
    """A pattern RE2 does not accept."""


class Match(Protocol):
    def groupdict(self) -> dict[str, str | None]: ...


class Pattern(Protocol):
    @property
    def pattern(self) -> str: ...

    def search(self, text: str) -> Match | None: ...


@functools.lru_cache(maxsize=1024)
def compile_pattern(pattern: str) -> Pattern:
    """`pattern` compiled by RE2. Raises `PatternError` with RE2's reason."""
    try:
        return cast(Pattern, re2.compile(pattern, options=_OPTIONS))
    except re2.error as error:
        reason = error.args[0] if error.args else error
        text = reason.decode(errors="replace") if isinstance(reason, bytes) else str(reason)
        if any(f"operator: {look}" in text for look in ("(?=", "(?!", "(?<")):
            text += " (lookaround is not supported)"
        elif any(f"sequence: \\{digit}" in text for digit in "123456789"):
            text += " (backreferences are not supported)"
        raise PatternError(text) from None
