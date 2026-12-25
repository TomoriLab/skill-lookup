"""Skill metadata and relevance ranking."""

import re
from collections.abc import Iterable
from heapq import nsmallest
from pathlib import Path
from typing import NamedTuple


class Skill(NamedTuple):
    location: str
    name: str
    description: str = ""

    @property
    def path(self) -> Path:
        # Keep canonical path strings in the catalog and parse paths only when needed.
        return Path(self.location)

    @classmethod
    def from_lines(cls, path: Path, lines: Iterable[str]) -> Skill:
        """Read just the name and description in a complete front matter block."""
        source = iter(lines)
        fallback = path.parent.name
        if next(source, "").strip().removeprefix("\ufeff") != "---":
            return cls(str(path), fallback)
        fields: dict[str, list[str]] = {}
        current = ""
        for raw in source:
            line = raw.rstrip()
            if line in {"---", "..."}:
                break
            if not line or line.lstrip().startswith("#"):
                continue
            if line[0].isspace():
                if current:
                    fields[current].append(line.strip())
                continue
            field, sep, value = line.partition(":")
            current = field if sep and field in {"name", "description"} else ""
            if current:
                value = value.strip()
                fields[current] = [] if value.startswith((">", "|")) else [value]
        else:
            return cls(str(path), fallback)

        def scalar(field: str) -> str:
            text = " ".join(" ".join(fields.get(field, [])).split())
            if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
                return text[1:-1]
            return text

        return cls(str(path), scalar("name") or fallback, scalar("description"))


_WORD_SPLIT_RE = re.compile(r"[-_/ ]+")


class SkillQuery:
    def __init__(self, text: str) -> None:
        self.terms = tuple(text.casefold().split())
        if not self.terms:
            raise ValueError("--find requires at least one word")
        self.phrase = " ".join(self.terms)

    def matches(self, skill: Skill) -> bool:
        text = f"{skill.name} {skill.description}".casefold()
        return all(term in text for term in self.terms)

    def _rank_title(self, title: str) -> tuple[bool, bool, int, bool, int, str]:
        words = tuple(_WORD_SPLIT_RE.split(title))
        word_set = frozenset(words)
        return (
            title != self.phrase,
            words != self.terms,
            -sum(term in word_set for term in self.terms),
            not title.startswith(self.phrase),
            -sum(term in title for term in self.terms),
            title,
        )

    def _rank(self, skill: Skill) -> tuple[bool, bool, int, bool, int, str]:
        return self._rank_title(skill.name.casefold())

    def select(self, skills: Iterable[Skill], limit: int = 5) -> list[Skill]:
        if limit < 1:
            raise ValueError("--limit must be positive")
        return nsmallest(limit, filter(self.matches, skills), key=self._rank)

    def select_indexed(
        self, indexed: Iterable[tuple[Skill, str, str]], limit: int = 5
    ) -> list[Skill]:
        """Rank against pre-casefolded (skill, title_lower, text_lower) tuples."""
        if limit < 1:
            raise ValueError("--limit must be positive")
        terms = self.terms
        matched = [item for item in indexed if all(term in item[2] for term in terms)]
        return [
            item[0]
            for item in nsmallest(limit, matched, key=lambda item: self._rank_title(item[1]))
        ]
