"""Communicative-function taxonomy, loaded from packaged JSON data.

The taxonomy is data, not code: editions and project-specific extensions are
JSON documents. See ``docs/design.md`` section 4.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from importlib import resources
from types import MappingProxyType
from typing import Any

DEFAULT_EDITION = "iso24617-2:2012"


class TaxonomyError(ValueError):
    """Raised when taxonomy data is inconsistent or an edition is unknown."""


@dataclass(frozen=True)
class Dimension:
    id: str
    label: str
    definition: str = ""


@dataclass(frozen=True)
class CommunicativeFunction:
    id: str
    label: str
    parent: str | None = None
    dimension: str | None = None  # None = general-purpose (usable in any dimension)
    definition: str = ""
    examples: tuple[str, ...] = ()
    responsive_to: str | None = None  # function (family) of the expected antecedent
    needs_feedback_target: bool = False


class Taxonomy:
    """Dimensions and communicative functions of one taxonomy edition."""

    def __init__(
        self,
        edition: str,
        dimensions: Iterable[Dimension],
        functions: Iterable[CommunicativeFunction],
    ) -> None:
        self.edition = edition
        dims: dict[str, Dimension] = {}
        for d in dimensions:
            if d.id in dims:
                raise TaxonomyError(f"duplicate dimension id: {d.id!r}")
            dims[d.id] = d
        fns: dict[str, CommunicativeFunction] = {}
        for f in functions:
            if f.id in fns:
                raise TaxonomyError(f"duplicate function id: {f.id!r}")
            fns[f.id] = f
        self.dimensions: Mapping[str, Dimension] = MappingProxyType(dims)
        self.functions: Mapping[str, CommunicativeFunction] = MappingProxyType(fns)
        self._check_consistency()

    # -- construction ------------------------------------------------------

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Taxonomy:
        try:
            dims = [Dimension(**d) for d in data["dimensions"]]
            fns = []
            for f in data["functions"]:
                f = dict(f)
                f["examples"] = tuple(f.get("examples", ()))
                fns.append(CommunicativeFunction(**f))
            return cls(data["edition"], dims, fns)
        except (KeyError, TypeError) as e:
            raise TaxonomyError(f"malformed taxonomy data: {e}") from e

    @classmethod
    def load(cls, edition: str = DEFAULT_EDITION) -> Taxonomy:
        """Load a packaged taxonomy edition, e.g. ``"iso24617-2:2012"``."""
        filename = edition.replace(":", "-") + ".json"
        res = resources.files("diamlkit.data").joinpath(filename)
        if not res.is_file():
            raise TaxonomyError(f"unknown taxonomy edition: {edition!r}")
        return cls.from_dict(json.loads(res.read_text(encoding="utf-8")))

    def extend(
        self,
        dimensions: Iterable[Dimension] = (),
        functions: Iterable[CommunicativeFunction] = (),
        edition: str | None = None,
    ) -> Taxonomy:
        """Return a new taxonomy with additional dimensions/functions."""
        return Taxonomy(
            edition or self.edition,
            [*self.dimensions.values(), *dimensions],
            [*self.functions.values(), *functions],
        )

    # -- queries -----------------------------------------------------------

    def is_a(self, function: str, ancestor: str) -> bool:
        """True if ``function`` equals ``ancestor`` or descends from it."""
        if function not in self.functions or ancestor not in self.functions:
            return False
        current: str | None = function
        while current is not None:
            if current == ancestor:
                return True
            current = self.functions[current].parent
        return False

    def allowed(self, function: str, dimension: str) -> bool:
        """General-purpose functions fit any dimension; others only their own."""
        fn = self.functions.get(function)
        if fn is None or dimension not in self.dimensions:
            return False
        return fn.dimension is None or fn.dimension == dimension

    def functions_for(self, dimension: str) -> list[CommunicativeFunction]:
        """All functions usable in ``dimension`` (general-purpose and specific)."""
        return [f for f in self.functions.values() if self.allowed(f.id, dimension)]

    def children(self, function: str) -> list[CommunicativeFunction]:
        return [f for f in self.functions.values() if f.parent == function]

    def ancestors(self, function: str) -> list[str]:
        """Ids of the ancestors of ``function``, nearest first."""
        out: list[str] = []
        current = self.functions[function].parent
        while current is not None:
            out.append(current)
            current = self.functions[current].parent
        return out

    # -- internals ---------------------------------------------------------

    def _check_consistency(self) -> None:
        for f in self.functions.values():
            if f.parent is not None and f.parent not in self.functions:
                raise TaxonomyError(f"{f.id!r}: unknown parent {f.parent!r}")
            if f.dimension is not None and f.dimension not in self.dimensions:
                raise TaxonomyError(f"{f.id!r}: unknown dimension {f.dimension!r}")
            if f.responsive_to is not None and f.responsive_to not in self.functions:
                raise TaxonomyError(f"{f.id!r}: unknown responsive_to {f.responsive_to!r}")
        for f in self.functions.values():  # cycle check
            seen = {f.id}
            current = f.parent
            while current is not None:
                if current in seen:
                    raise TaxonomyError(f"cycle in function hierarchy at {current!r}")
                seen.add(current)
                current = self.functions[current].parent

    def __repr__(self) -> str:
        return (
            f"Taxonomy({self.edition!r}, {len(self.dimensions)} dimensions, "
            f"{len(self.functions)} functions)"
        )
