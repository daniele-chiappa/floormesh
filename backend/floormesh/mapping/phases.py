"""Where heavy map work spends its time: phases timed while someone asks (`timing`), for
the log of each job and for benches; outside `timing`, `phase` costs nothing.

A phase's name says what holds it (`import.read` inside `import`): phases nest, so their
times do not add up. The same phase timed again adds up (a floor's sources, one by one).
"""

import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar


class Phases:
    def __init__(self) -> None:
        self.seconds: dict[str, float] = {}

    def add(self, name: str, seconds: float) -> None:
        self.seconds[name] = self.seconds.get(name, 0.0) + seconds

    def rounded(self, digits: int = 2) -> dict[str, float]:
        return {name: round(seconds, digits) for name, seconds in self.seconds.items()}


_current: ContextVar[Phases | None] = ContextVar("phases", default=None)


@contextmanager
def timing() -> Iterator[Phases]:
    """Time the phases of what runs inside, worker threads started from here included
    (`asyncio.to_thread` copies the context)."""
    phases = Phases()
    token = _current.set(phases)
    try:
        yield phases
    finally:
        _current.reset(token)


@contextmanager
def phase(name: str) -> Iterator[None]:
    phases = _current.get()
    if phases is None:
        yield
        return
    started = time.perf_counter()
    try:
        yield
    finally:
        phases.add(name, time.perf_counter() - started)


def record(seconds: Mapping[str, float]) -> None:
    """Phases timed elsewhere (a job's process), added to the current `timing`."""
    phases = _current.get()
    if phases is not None:
        for name, spent in seconds.items():
            phases.add(name, spent)
