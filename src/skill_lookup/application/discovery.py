"""Discover skills without reading the body of a cached document."""

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple, Protocol

from skill_lookup.application import Signature, Source
from skill_lookup.domain.skills import Skill, SkillQuery


class SkillSource(Protocol):
    def scan(self, roots: Sequence[Path]) -> dict[str, Signature]: ...
    def metadata(self, source: Source) -> Skill: ...


class CachedSkill(NamedTuple):
    signature: Signature
    skill: Skill


class MetadataCache(Protocol):
    def load_metadata(self, paths: Collection[str]) -> dict[str, CachedSkill]: ...
    def save_metadata(self, changed: Mapping[Source, Skill]) -> None: ...


class DiscoveryReport(NamedTuple):
    skills: list[Skill]
    scanned: int
    cached: int


class Discovery:
    def __init__(self, files: SkillSource, cache: MetadataCache) -> None:
        self.files = files
        self.cache = cache

    def find(
        self, query: SkillQuery, roots: Sequence[Path] = (), limit: int = 5, *, fuzzy: bool = False
    ) -> DiscoveryReport:
        return self.find_many([query], roots, limit, fuzzy=fuzzy)[0]

    def find_many(
        self,
        queries: Sequence[SkillQuery],
        roots: Sequence[Path] = (),
        limit: int = 5,
        *,
        fuzzy: bool = False,
    ) -> list[DiscoveryReport]:
        if not queries:
            return []
        versions = self.files.scan(roots)
        cached = self.cache.load_metadata(versions.keys())
        changed: dict[Source, Skill] = {}
        live: list[Skill] = []
        # All queries use one ordered snapshot. Cached rows alone never qualify.
        for path, version in versions.items():
            row = cached.get(path)
            if row and row.signature == version:
                live.append(row.skill)
                continue
            source = Source(Path(path), version)
            try:
                skill = self.files.metadata(source)
            except OSError, UnicodeError:
                continue
            changed[source] = skill
            live.append(skill)
        if changed:
            self.cache.save_metadata(changed)
        indexed = [
            (skill, skill.name.casefold(), f"{skill.name} {skill.description}".casefold())
            for skill in live
        ]
        return [
            DiscoveryReport(
                query.select_indexed(indexed, limit, fuzzy=fuzzy),
                len(live),
                len(live) - len(changed),
            )
            for query in queries
        ]
