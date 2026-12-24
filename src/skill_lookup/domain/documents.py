"""ATX headings and the different boundaries used for reading and searching."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path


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
        entries = [f"{'#' * depth} {title}" for _, depth, title in self._headings(lines)]
        return ("\n".join(entries) + "\n") if entries else ""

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
