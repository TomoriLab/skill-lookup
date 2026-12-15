"""Inputs and validity rules for saved observations."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import NewType

Fingerprint = NewType("Fingerprint", str)


@dataclass(frozen=True, slots=True)
class Dependencies:
    files: tuple[str, ...]
    skills: tuple[str, ...]
    context: tuple[str, ...]

    @classmethod
    def collect(
        cls, files: Iterable[str] = (), skills: Iterable[str] = (), context: Iterable[str] = ()
    ) -> Dependencies:
        return cls(
            tuple(sorted(set(files))), tuple(sorted(set(skills))), tuple(sorted(set(context)))
        )

    def matches(self, requested: Dependencies, *, separator: str = "/") -> bool:
        # A caller may omit file and skill filters, but must always supply the full context.
        if requested.context != self.context or (
            requested.skills and requested.skills != self.skills
        ):
            return False
        if not requested.files:
            return True
        return {name.replace(separator, "/") for name in requested.files} == {
            name.replace(separator, "/") for name in self.files
        }


@dataclass(frozen=True, slots=True)
class Memory:
    key: str
    dependencies: Dependencies
    fingerprint: Fingerprint
    result: str
    evidence: str
