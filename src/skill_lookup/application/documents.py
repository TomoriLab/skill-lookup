"""Read versioned documents and search only the selected sources."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Literal, NamedTuple, Protocol

from skill_lookup.application import Source
from skill_lookup.domain.documents import Markdown, Passage


class DocumentHandle(Protocol):
    @property
    def source(self) -> Source: ...
    def read(self) -> Markdown: ...


class DocumentFiles(Protocol):
    def open_document(self, path: Path) -> AbstractContextManager[DocumentHandle]: ...


class DocumentCache(Protocol):
    def get_document(self, source: Source) -> Markdown | None: ...
    def save_documents(self, documents: Mapping[Source, Markdown]) -> bool: ...


class LoadedDocument(NamedTuple):
    name: str
    source: Source
    document: Markdown
    cached: bool


class Reading(NamedTuple):
    name: str
    status: Literal["hit", "refreshed", "source"]
    text: str


class DocumentReader:
    def __init__(self, files: DocumentFiles, cache: DocumentCache) -> None:
        self.files = files
        self.cache = cache

    def load(self, path: Path, name: str) -> LoadedDocument:
        # Open the file first so a cache hit still requires access to the original.
        with self.files.open_document(path) as handle:
            cached = self.cache.get_document(handle.source)
            document = cached if cached is not None else handle.read()
            return LoadedDocument(name, handle.source, document, cached is not None)

    def finish(
        self,
        loaded: Sequence[LoadedDocument],
        section: str | Sequence[str] | None = None,
        *,
        toc: bool = False,
        max_tokens: int | None = None,
    ) -> list[Reading]:
        changes = {item.source: item.document for item in loaded if not item.cached}
        refreshed = bool(changes) and self.cache.save_documents(changes)
        sections = (section,) if isinstance(section, str) else tuple(section) if section else ()
        readings: list[Reading] = []
        for item in loaded:
            if toc:
                body = item.document.toc()
            elif len(sections) == 1:
                body = item.document.section(sections[0])
            elif sections:
                body = item.document.sections(sections)
            else:
                body = item.document.text
            if max_tokens is not None:
                body = Markdown.truncate_budget(body, max_tokens)
            readings.append(
                Reading(
                    item.name,
                    "hit" if item.cached else "refreshed" if refreshed else "source",
                    body,
                )
            )
        return readings


class SearchFiles(Protocol):
    def versions(self, paths: Iterable[Path]) -> Sequence[Source]: ...
    def read_version(self, source: Source) -> Markdown: ...


class PassageIndex(Protocol):
    def search(
        self, sources: Sequence[Source], terms: tuple[str, ...], load: Callable[[Source], Markdown]
    ) -> list[Passage]: ...


class SearchResult(NamedTuple):
    terms: tuple[str, ...]
    passages: list[Passage]


class PassageSearch:
    def __init__(self, files: SearchFiles, index: PassageIndex) -> None:
        self.files = files
        self.index = index

    def search(self, paths: Iterable[Path], query: str) -> SearchResult:
        terms = tuple(dict.fromkeys(query.lower().split()))
        if not terms:
            raise ValueError("Provide at least one search term")
        sources = self.files.versions(paths)
        if not sources:
            return SearchResult(terms, [])
        return SearchResult(terms, self.index.search(sources, terms, self.files.read_version))
