"""Asynchronous access to the same use cases as the command line."""

import asyncio
import os
from collections.abc import Callable, Sequence
from contextlib import suppress
from pathlib import Path

from skill_lookup.application.discovery import Discovery, DiscoveryReport
from skill_lookup.application.documents import (
    DocumentReader,
    LoadedDocument,
    PassageSearch,
    Reading,
    SearchResult,
)
from skill_lookup.domain.skills import SkillQuery
from skill_lookup.infrastructure.cache import SQLiteCache
from skill_lookup.infrastructure.files import SkillFiles
lazy from skill_lookup.application.memory import ResultMemory
lazy from skill_lookup.domain.memory import Dependencies, Memory
lazy from skill_lookup.infrastructure.fingerprints import RepositoryInputs
lazy from skill_lookup.infrastructure.index import SQLitePassageIndex
lazy from skill_lookup.infrastructure.memories import SQLiteMemoryStore


class InvalidRequest(ValueError):
    """The requested operation has incompatible arguments."""


class AsyncSkillLookup:
    """Use one client per event loop. Workers own their file handles and SQLite connections."""

    def __init__(
        self,
        *,
        root: Path | None = None,
        database: Path | None = None,
        home: Path | None = None,
        extra_roots: Sequence[Path] | None = None,
        max_concurrency: int = 4,
    ) -> None:
        if max_concurrency < 1:
            raise InvalidRequest("max_concurrency must be positive")
        custom_home = home is not None
        home = home if home is not None else Path.home()
        root = root or Path(os.environ.get("CODEX_HOME", home / ".codex")) / "skills"
        cache = Path(os.environ.get("XDG_CACHE_HOME", home / ".cache")).absolute()
        data_home = (
            home / ".local" / "share"
            if custom_home
            else Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share")).expanduser()
        )
        store = data_home / "skill-lookup" / "skills"
        if extra_roots is None:
            raw_dirs = os.environ.get("SKILL_LOOKUP_DIRS", "")
            extra_roots = tuple(Path(item) for item in raw_dirs.split(os.pathsep) if item.strip())
        self.database = database or cache / "codex-skill-lookup" / "v1.sqlite3"
        self.files = SkillFiles(root, home=home, extra_roots=extra_roots, store=store)
        self.cache = SQLiteCache(self.database)
        self._limit = max_concurrency
        self._slots = asyncio.Semaphore(max_concurrency)

    async def _run[**P, R](
        self, operation: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs
    ) -> R:
        async with self._slots:
            # Cancellation cannot interrupt a native read. Keep its slot until cleanup finishes.
            job = asyncio.create_task(asyncio.to_thread(operation, *args, **kwargs))
            try:
                return await asyncio.shield(job)
            except asyncio.CancelledError:
                cleanup = asyncio.gather(job, return_exceptions=True)
                while not cleanup.done():
                    with suppress(asyncio.CancelledError):
                        await asyncio.shield(cleanup)
                raise

    async def find(
        self, query: str, *, roots: Sequence[Path] = (), limit: int = 5, fuzzy: bool = False
    ) -> DiscoveryReport:
        return (await self.find_many([query], roots=roots, limit=limit, fuzzy=fuzzy))[0]

    async def find_many(
        self,
        queries: Sequence[str],
        *,
        roots: Sequence[Path] = (),
        limit: int = 5,
        fuzzy: bool = False,
    ) -> list[DiscoveryReport]:
        """Rank multiple queries against a single fresh catalog scan."""
        if limit < 1:
            raise InvalidRequest("--limit must be positive")
        requested = [SkillQuery(query) for query in queries]

        def discover() -> list[DiscoveryReport]:
            directories = [path.expanduser() for path in roots]
            for directory in directories:
                if not directory.is_dir():
                    raise InvalidRequest(f"Expected a skill directory: {directory}")
            return Discovery(self.files, self.cache).find_many(
                requested, directories, limit, fuzzy=fuzzy
            )

        return await self._run(discover)

    async def read(
        self,
        *names: str,
        section: str | Sequence[str] | None = None,
        toc: bool = False,
        max_tokens: int | None = None,
    ) -> list[Reading]:
        """Resolve and deduplicate the bundle before launching an ordered batch of reads."""
        if not names:
            raise InvalidRequest("provide a skill name or Markdown path")
        paths = await self._run(self.files.resolve, names)
        if section and len(paths) != 1:
            raise InvalidRequest("--section requires one document")
        reader = DocumentReader(self.files, self.cache)
        # Only the event loop advances the iterator. Threads own their open documents.
        pending = iter(paths.items())
        loaded: dict[Path, LoadedDocument] = {}

        async def consume() -> None:
            for path, name in pending:
                loaded[path] = await self._run(reader.load, path, name)

        try:
            async with asyncio.TaskGroup() as tasks:
                for _ in range(min(len(paths), self._limit)):
                    tasks.create_task(consume())
        except* (OSError, ValueError) as errors:
            raise errors.exceptions[0] from None
        return await self._run(
            reader.finish,
            [loaded[path] for path in paths],
            section,
            toc=toc,
            max_tokens=max_tokens,
        )

    async def search(self, query: str, *names: str) -> SearchResult:
        if not names:
            raise InvalidRequest("provide a skill name or Markdown path")

        def search_files() -> SearchResult:
            paths = self.files.resolve(names, search=True)
            index = SQLitePassageIndex(self.database)
            return PassageSearch(self.files, index).search(paths, query)

        return await self._run(search_files)

    def _memory(self, repo: Path) -> ResultMemory:
        root = repo.resolve(strict=True)
        if not root.is_dir():
            raise InvalidRequest("--repo must be a directory")
        return ResultMemory(
            SQLiteMemoryStore(self.database, root),
            RepositoryInputs(root, self.files),
            separator=os.sep,
        )

    async def remember(
        self,
        key: str,
        dependencies: Dependencies,
        result: str,
        evidence: str,
        *,
        repo: Path = Path("."),
    ) -> None:
        if not dependencies.files or not dependencies.skills:
            raise InvalidRequest("remember requires both file and skill inputs")
        if not all(value.strip() for value in (key, result, evidence)):
            raise InvalidRequest("key, result and evidence must not be blank")
        await self._run(lambda: self._memory(repo).remember(key, dependencies, result, evidence))

    async def recall(
        self, key: str, dependencies: Dependencies | None = None, *, repo: Path = Path(".")
    ) -> Memory | None:
        if not key.strip():
            raise InvalidRequest("key must not be blank")
        return await self._run(
            lambda: self._memory(repo).recall(key, dependencies or Dependencies.collect())
        )

    async def search_memories(
        self, query: str, dependencies: Dependencies | None = None, *, repo: Path = Path(".")
    ) -> list[str]:
        if not query.strip():
            raise InvalidRequest("search must not be blank")
        return await self._run(
            lambda: self._memory(repo).search(query, dependencies or Dependencies.collect())
        )
