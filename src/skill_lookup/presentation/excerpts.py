"""Plain and compact result lines for the command-line interface."""

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from skill_lookup.domain.documents import Passage, grapheme_slice

if TYPE_CHECKING:
    from skill_lookup.domain.skills import Skill


def _match_offset(text: str, terms: Sequence[str], normalize: Callable[[str], str]) -> int:
    folded = normalize(text)
    offset = min((i for term in terms if (i := folded.find(term)) >= 0), default=0)
    if len(folded) == len(text):
        return offset
    # Case folding can expand a single character, such as ß, into multiple code points.
    for index, char in enumerate(text):
        offset -= len(normalize(char))
        if offset < 0:
            return index
    return 0


def preview(
    text: str, terms: Sequence[str], width: int, *, normalize: Callable[[str], str] = str.casefold
) -> str:
    if len(text) <= width:
        return text
    offset = _match_offset(text, terms, normalize)
    # Reserve room for ellipses and keep the matching word in the excerpt.
    start = min(max(0, offset - width // 3), len(text) - width + 3)
    if start:
        space = text.find(" ", start, offset)
        if space >= 0:
            start = space + 1
    prefix = "..." if start else ""
    end = start + width - len(prefix)
    if end >= len(text):
        return prefix + grapheme_slice(text, start, end)
    end -= 3
    space = text.rfind(" ", offset + 1, end)
    if space >= 0:
        end = space
    return prefix + grapheme_slice(text, start, end).rstrip(" .") + "..."


def skill_excerpt(skill: Skill, terms: Sequence[str], width: int = 160) -> str:
    title = skill.name.casefold()
    triggers = [term for term in terms if term not in title]
    return preview(skill.description, triggers, width)


def passage_excerpt(passage: Passage, terms: Sequence[str], *, compact: bool = False) -> str:
    text = " ".join(passage.body.split())
    if compact:
        return preview(text, terms, 80, normalize=str.lower)
    offset = max(0, _match_offset(text, terms, str.lower) - 32)
    return grapheme_slice(text, offset, offset + 150)


class Renderer:
    def __init__(self, compact_target: Callable[[Path], str] | None = None) -> None:
        self.compact_target = compact_target

    def skill(self, skill: Skill, terms: Sequence[str]) -> str:
        if self.compact_target:
            path = skill.path
            target = self.compact_target(path)
            label = f"[{skill.name}] " if skill.name != path.parent.name else ""
            return f"{target}\t{label}{skill_excerpt(skill, terms, 80)}"
        return f"{skill.name}\t{skill.location}\t{skill_excerpt(skill, terms)}"

    def passage(self, passage: Passage, terms: Sequence[str]) -> str:
        if self.compact_target:
            target = self.compact_target(passage.path)
            excerpt = passage_excerpt(passage, terms, compact=True)
            return f"{target}\t{passage.heading}\t{excerpt}"
        return f"{passage.path} | {passage.heading}\n{passage_excerpt(passage, terms)}"
