"""A simulated warehouse system (ADR-0040): a simulator's `stock`, the state of a map's
storage locations as a WMS would tell it.

At first it gives every location of the published map without a state one: a pallet of an
article (full, or partly picked), empty, or now and then blocked. Locations that already
have a state keep it, so that a restart goes on from where the warehouse was. Then, every
`every`, a task: a pallet put away in an empty location, or some of an article picked
from one. With AGVs, each task goes to the next one in turn as its `target`, and is done
(the location's state changes) when that AGV is given its next task.

It writes through the connector context's `locations` (a database), as the connector's
source; without one there is no stock to keep.
"""

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Final

import structlog
from pydantic import Field

from floormesh.connectors.base import ConnectorConfig, LocationSink
from floormesh.core.locations import (
    LocationItem,
    LocationState,
    LocationStateEntry,
    Occupancy,
)
from floormesh.core.types import Duration, Identifier

log = structlog.get_logger(__name__)

PRODUCTS: Final = (
    "Bolts M8",
    "Washers 10 mm",
    "Cable ties",
    "Hydraulic hoses",
    "Bearings 6204",
    "Gear oil 20 l",
    "Steel brackets",
    "Copper wire",
    "Pallet wrap",
    "Safety gloves",
    "Filters",
    "Sensors",
)

PALLETS: Final = (24, 36, 48, 60, 80, 120)
"""What a pallet of an article holds."""

CODES_EVERY: Final = timedelta(minutes=1)
"""How often the map's locations are read again (it may have been published anew)."""


class WarehouseStock(ConnectorConfig):
    """The stock of a map's storage locations, as a warehouse system would tell it."""

    map: Identifier
    articles: int = Field(default=40, ge=1, le=10_000)
    """Articles `SKU-0001`…, each with a description and its pallet's size."""

    fill: float = Field(default=0.6, ge=0, le=1)
    """How full the warehouse is at first: about this share of the locations without a
    state get a pallet."""

    group: int = Field(default=0, ge=0, le=64)
    """Locations whose codes share their first `group` characters (a rack's column, say)
    fill alike: mostly full, mostly empty, or mixed. 0: each on its own."""

    blocked: float = Field(default=0.01, ge=0, le=1)
    """Share of them blocked (a damaged beam), never used."""

    every: Duration = timedelta(seconds=4)
    """Between two tasks: a pallet put away, or some of an article picked."""


@dataclass(frozen=True, slots=True)
class Article:
    code: str
    description: str
    pallet: int


class StockSimulation:
    def __init__(
        self,
        config: WarehouseStock,
        rng: random.Random,
        *,
        seed: int,
        source: str,
        sink: Callable[[], LocationSink | None],
    ) -> None:
        self.config = config
        self._rng = rng
        self._seed = seed
        self._source = source
        self._sink = sink
        self.articles = [
            Article(f"SKU-{n:04d}", PRODUCTS[(n - 1) % len(PRODUCTS)], rng.choice(PALLETS))
            for n in range(1, config.articles + 1)
        ]
        self._by_code = {a.code: a for a in self.articles}
        self.codes: list[str] = []
        self._codes_at: timedelta | None = None
        self._next_task = config.every
        self._told_no_sink = False

    # --- the map's locations ---------------------------------------------------------------

    def ready(self, elapsed: timedelta) -> bool:
        """Whether there are locations to keep: read them (again, now and then), and give
        those without a state their first one."""
        sink = self._sink()
        if sink is None:
            if not self._told_no_sink:
                log.warning("the simulated stock needs a database", map=self.config.map)
                self._told_no_sink = True
            return False
        if self._codes_at is None or elapsed - self._codes_at >= CODES_EVERY or not self.codes:
            self._codes_at = elapsed
            codes = sink.codes(self.config.map)
            if codes != self.codes:
                self.codes = codes
                self._fill(sink)
        return bool(self.codes)

    def _fill(self, sink: LocationSink) -> None:
        entries = [
            self.first_state(code)
            for code in self.codes
            if sink.state(self.config.map, code) is None
        ]
        if entries:
            self._submit(sink, entries)
            log.info("simulated stock filled", map=self.config.map, locations=len(entries))

    def first_state(self, code: str) -> LocationStateEntry:
        """A location's first state, the same for the same seed and code."""
        rng = random.Random(f"{self._seed}:{code}")  # noqa: S311 - a simulation
        if rng.random() < self.config.blocked:
            return LocationStateEntry(
                code=code, occupancy="blocked", attributes={"reason": "damaged beam"}
            )
        fullness = self._fullness(code)
        if rng.random() < fullness:
            article = rng.choice(self.articles)
            whole = fullness > 0.9 or rng.random() < 0.5
            share = 1.0 if whole else rng.uniform(0.3, 0.75)
            qty = max(1, round(article.pallet * share))
            return self._holding(code, article, qty, f"L{rng.randint(1000, 9999)}")
        return LocationStateEntry(code=code, occupancy="empty")

    def _fullness(self, code: str) -> float:
        """How likely a location is to hold a pallet at first: its group's (mostly full,
        mostly empty or mixed, about `fill` full in all), or `fill` on its own."""
        fill = self.config.fill
        if not self.config.group:
            return fill
        group = random.Random(f"{self._seed}:{code[: self.config.group]}")  # noqa: S311
        return group.choices((0.05, 0.5, 0.95), weights=(1 - fill, 0.5, fill))[0]

    def _holding(
        self, code: str, article: Article, qty: int, lot: str | None
    ) -> LocationStateEntry:
        item = LocationItem(
            article=article.code, description=article.description, qty=qty, unit="pc", lot=lot
        )
        occupancy: Occupancy = "full" if qty >= article.pallet * 0.75 else "partial"
        return LocationStateEntry(code=code, occupancy=occupancy, items=(item,))

    # --- tasks -----------------------------------------------------------------------------

    def due(self, elapsed: timedelta) -> int:
        """Tasks whose time has come."""
        count = 0
        while elapsed >= self._next_task:
            self._next_task += self.config.every
            count += 1
        return count

    def next_location(self) -> str | None:
        """Where the next task is: a location that is not blocked."""
        sink = self._sink()
        if sink is None or not self.codes:
            return None
        for _ in range(10):
            code = self._rng.choice(self.codes)
            state = sink.state(self.config.map, code)
            if state is None or state.occupancy != "blocked":
                return code
        return None

    def complete(self, code: str) -> None:
        """Do the task at a location: put a pallet away if it is empty, pick some of what
        it holds otherwise."""
        sink = self._sink()
        if sink is None:
            return
        state = sink.state(self.config.map, code)
        self._submit(sink, [self.after_task(code, state)])

    def after_task(self, code: str, state: LocationState | None) -> LocationStateEntry:
        held = state.items[0] if state is not None and state.items else None
        if state is not None and state.occupancy == "blocked":
            return LocationStateEntry(code=code, occupancy="blocked", attributes=state.attributes)
        if held is None or not held.qty:
            article = self._rng.choice(self.articles)
            return self._holding(code, article, article.pallet, f"L{self._rng.randint(1000, 9999)}")
        article = self._by_code.get(held.article) or Article(held.article, "", int(held.qty))
        left = int(held.qty) - self._rng.randint(1, max(1, article.pallet // 4))
        if left <= 0:
            return LocationStateEntry(code=code, occupancy="empty")
        return self._holding(code, article, left, held.lot)

    def _submit(self, sink: LocationSink, entries: Sequence[LocationStateEntry]) -> None:
        problem = sink.submit(self.config.map, entries, self._source)
        if problem is not None:
            log.debug("simulated stock refused", map=self.config.map, problem=problem)
