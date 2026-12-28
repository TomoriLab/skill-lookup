"""ATX headings and the different boundaries used for reading and searching."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
lazy from unicodedata import iter_graphemes


def grapheme_slice(text: str, start: int, end: int) -> str:
    """Keep only complete grapheme clusters within a code point budget."""
    if start == 0 and end >= len(text):
        return text
    if text.isascii() and "\r" not in text:
        return text[start:end]
    # Begin at the preceding space so a cut inside a cluster cannot create a new boundary.
    left = max(0, text.rfind(" ", 0, start))
    for cluster in iter_graphemes(text, left):
        right = left + len(str(cluster))
        if left < start < right:
            start = right
        if right > end:
            return text[start:left]
        left = right
    return text[start:end]


@dataclass(frozen=True, slots=True)
class Passage:
    path: Path
    heading: str
    body: str


_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


@dataclass(frozen=True, slots=True)
class Markdown:
    text: str

    @staticmethod
    def _headings(lines: list[str]) -> Iterator[tuple[int, int, str]]:
        fence = ""
        for index, line in enumerate(lines):
            marker = _FENCE_RE.match(line)
            if marker:
                token = marker[1]
                if not fence:
                    fence = token
                elif token.startswith(fence) and not line.strip()[len(token) :]:
                    fence = ""
                continue
            match = _HEADING_RE.match(line)
            if match and not fence:
                yield index, len(match[1]), match[2]

    def toc(self) -> str:
        lines = self.text.removeprefix("\ufeff").splitlines()
        headings = list(self._headings(lines))
        if not headings:
            return ""
        entries: list[str] = []
        for pos, (start, depth, title) in enumerate(headings):
            end = next(
                (i for i, level, _ in headings[pos + 1 :] if level <= depth),
                len(lines),
            )
            section_lines = lines[start:end]
            approx_tokens = max(1, sum(len(line) for line in section_lines) // 4)
            entries.append(f"{'#' * depth} {title} (~{approx_tokens} tok, {len(section_lines)}L)")
        return "\n".join(entries) + "\n"

    def sections(self, headings: tuple[str, ...]) -> str:
        return "\n".join(self.section(heading).rstrip("\n") for heading in headings) + "\n"

    @staticmethod
    def truncate_budget(text: str, max_tokens: int) -> str:
        if max_tokens < 1:
            raise ValueError("--max-tokens must be positive")
        max_chars = max_tokens * 4
        if len(text) <= max_chars:
            return text
        # The last line includes the first character beyond the budget.
        lines = text[: max_chars + 1].splitlines(keepends=True)
        body = "".join(lines[:-1]) if len(lines) > 1 else grapheme_slice(text, 0, max_chars)
        return (
            body.rstrip("\r\n")
            + f"\n\n[truncated at ~{max_tokens} tokens; use --toc and --section]\n"
        )

    def section(self, heading: str) -> str:
        lines = self.text.removeprefix("\ufeff").splitlines(keepends=True)
        matches = self._headings(lines)
        for start, depth, title in matches:
            if title == heading:
                end = next((i for i, level, _ in matches if level <= depth), len(lines))
                return "".join(lines[start:end])
        raise ValueError(f"Heading not found: {heading}")

    def passages(self) -> Iterator[tuple[str, str]]:
        lines = self.text.removeprefix("\ufeff").splitlines()
        start = 0
        heading = "(preamble)"
        for index, _, title in self._headings(lines):
            if index > start or start:
                yield heading, "\n".join(lines[start:index])
            heading, start = title, index + 1
        yield heading, "\n".join(lines[start:])
