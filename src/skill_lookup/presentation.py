"""Plain and compact result lines for the command-line interface."""

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from skill_lookup.domain.documents import Passage
    from skill_lookup.domain.skills import Skill


def preview(text: str, terms: Sequence[str], width: int) -> str:
    if len(text) <= width:
        return text
    folded = text.casefold()
    offset = min((index for term in terms if (index := folded.find(term)) >= 0), default=0)
    # Reserve room for ellipses and keep the matching word in the excerpt.
    start = min(max(0, offset - width // 3), len(text) - width + 3)
    if start:
        space = text.find(" ", start, offset)
        if space >= 0:
            start = space + 1
    prefix = "..." if start else ""
    end = start + width - len(prefix)
    if end >= len(text):
        return prefix + text[start:]
    end -= 3
    space = text.rfind(" ", offset + 1, end)
    if space >= 0:
        end = space
    return prefix + text[start:end].rstrip(" .") + "..."


class Renderer:
    def __init__(self, compact_target: Callable[[Path], str] | None = None) -> None:
        self.compact_target = compact_target

    def skill(self, skill: Skill, terms: Sequence[str]) -> str:
        title = skill.name.casefold()
        triggers = [term for term in terms if term not in title]
        if self.compact_target:
            path = skill.path
            target = self.compact_target(path)
            label = f"[{skill.name}] " if skill.name != path.parent.name else ""
            return f"{target}\t{label}{preview(skill.description, triggers, 80)}"
        return f"{skill.name}\t{skill.location}\t{preview(skill.description, triggers, 160)}"

    def passage(self, passage: Passage, terms: Sequence[str]) -> str:
        text = " ".join(passage.body.split())
        if self.compact_target:
            target = self.compact_target(passage.path)
            return f"{target}\t{passage.heading}\t{preview(text, terms, 80)}"
        lower = text.lower()
        offsets = (lower.find(term) for term in terms)
        offset = max(0, min((n for n in offsets if n >= 0), default=0) - 32)
        return f"{passage.path} | {passage.heading}\n{text[offset : offset + 150]}"
