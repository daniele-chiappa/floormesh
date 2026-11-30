"""All widget packages, and which one draws a given entity or link."""

import hashlib
from collections.abc import Iterable, Mapping
from functools import cache
from pathlib import Path
from typing import Any, Final

import structlog

from floormesh.core.entity import Entity
from floormesh.core.expressions import entity_context
from floormesh.widgets.package import MANIFEST, WidgetError, WidgetPackage, load_package

log = structlog.get_logger(__name__)

BUILTIN: Final = Path(__file__).parent / "builtin"
GENERIC: Final = "generic"
GENERIC_LINK: Final = "generic-link"


@cache
def _builtin_generic_link() -> WidgetPackage:
    return load_package(BUILTIN / GENERIC_LINK)


class WidgetRegistry:
    def __init__(self, packages: Iterable[WidgetPackage]) -> None:
        self._packages: dict[str, WidgetPackage] = {}
        for package in packages:
            if package.id in self._packages:
                raise WidgetError(f"two widgets are called {package.id!r}")
            self._packages[package.id] = package
        if GENERIC not in self._packages:
            raise WidgetError(f"the built-in {GENERIC!r} widget is missing")
        # Most specific first; ties in id order, so the choice is stable.
        ordered = sorted(self._packages.values(), key=lambda p: (-p.spec.match.specificity, p.id))
        # Those without a `match` match nothing by themselves: never tried.
        self._ordered = [
            p for p in ordered if p.spec.type == "entity" and p.spec.match.specificity > 0
        ]
        self.person_attributes = frozenset(
            name for p in self._packages.values() for name in p.spec.person_attributes()
        )
        """Attributes some widget says name people: entities with none of them need no care."""
        self._links = [p for p in ordered if p.spec.type == "link"]

    @classmethod
    def load(cls, directories: Iterable[Path] = ()) -> "WidgetRegistry":
        """Load the built-in widgets, then every package found in `directories`."""
        packages: list[WidgetPackage] = []
        problems: list[str] = []
        for directory in (BUILTIN, *directories):
            for root in sorted(p.parent for p in directory.glob(f"*/{MANIFEST}")):
                try:
                    packages.append(load_package(root))
                except WidgetError as error:
                    problems.append(str(error))
        if problems:
            raise WidgetError("\n".join(problems))
        registry = cls(packages)
        log.info("widgets loaded", widgets=registry.ids)
        return registry

    @classmethod
    def layered(
        cls, system: Iterable[WidgetPackage], custom: Iterable[WidgetPackage]
    ) -> "WidgetRegistry":
        """System packages, each replaced by the custom package with its id (ADR-0018)."""
        packages = {package.id: package for package in system}
        for package in custom:
            packages[package.id] = package
        return cls(packages.values())

    @property
    def checksum(self) -> str:
        """Changes whenever any widget does: clients compare it to know their library is stale."""
        digest = hashlib.sha256()
        for package in self.packages():
            digest.update(f"{package.id}:{package.checksum};".encode())
        return digest.hexdigest()[:16]

    @property
    def ids(self) -> list[str]:
        return sorted(self._packages)

    def get(self, widget_id: str) -> WidgetPackage | None:
        return self._packages.get(widget_id)

    def packages(self) -> list[WidgetPackage]:
        return [self._packages[i] for i in self.ids]

    def match(self, entity: Entity) -> WidgetPackage:
        """The most specific widget matching the entity (the generic one otherwise).

        Widgets without a `match` are only used where they are named (fixtures).
        """
        context: Mapping[str, Any] | None = None
        for package in self._ordered:
            match = package.spec.match
            if match.kind is not None and match.kind != entity.kind:
                continue
            if match.tags_any and not set(match.tags_any) & set(entity.tags):
                continue
            if match.where is not None:
                context = context or entity_context(entity)
                if not match.where.matches(context):
                    continue
            return package
        return self._packages[GENERIC]

    def match_link(self, context: Mapping[str, Any], widget: str | None = None) -> WidgetPackage:
        """The link widget named (if it is one), else the most specific matching the link's
        context (`widgets.links.link_context`), else the generic one."""
        named = self._packages.get(widget) if widget else None
        if named is not None and named.spec.type == "link":
            return named
        for package in self._links:
            match = package.spec.match
            if match.specificity == 0:
                break
            if match.kind is not None and match.kind != context.get("kind"):
                continue
            if match.tags_any and not set(match.tags_any) & set(context.get("tags", ())):
                continue
            if match.where is not None and not match.where.matches(context):
                continue
            return package
        return self._packages.get(GENERIC_LINK) or _builtin_generic_link()
