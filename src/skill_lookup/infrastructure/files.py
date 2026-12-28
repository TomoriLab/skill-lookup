"""Resolve names, walk linked skill collections and read versioned files."""

import os
from collections.abc import Generator, Iterable, Iterator, Sequence
from contextlib import contextmanager
from functools import cached_property
from pathlib import Path
from typing import BinaryIO

from skill_lookup.application import Signature, Source
from skill_lookup.domain.documents import Markdown
from skill_lookup.domain.skills import Skill


def signature(stat: os.stat_result) -> Signature:
    fields = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    return Signature(":".join(map(str, fields)))


def path_signature(path: Path) -> Signature:
    if os.name == "nt":
        # Windows path and handle queries can report different ctime values.
        with path.open("rb") as stream:
            return signature(os.fstat(stream.fileno()))
    return signature(path.stat())


class OpenDocument:
    def __init__(self, path: Path, stream: BinaryIO) -> None:
        self.stream = stream
        self.source = Source(path, signature(os.fstat(stream.fileno())))

    def read(self) -> Markdown:
        body = self.stream.read().decode("utf-8")
        if signature(os.fstat(self.stream.fileno())) != self.source.signature:
            raise OSError(f"Source changed during lookup: {self.source.path}. Retry.")
        return Markdown(body)


class SkillFiles:
    ignored_directories = frozenset({".git", "__pycache__", "node_modules"})
    writing_core = "ko-writing-core/SKILL.md"
    optional_writing_skill = "humanize-korean/SKILL.md"
    writing_guides = (
        "effective-writing/SKILL.md",
        "effective-writing/references/base-writing.md",
        "ai-slop-thresher/SKILL.md",
        optional_writing_skill,
    )
    aliases = frozenset({"ko-writing", "ko-writing-full"})

    def __init__(
        self,
        root: Path,
        *,
        home: Path | None = None,
        extra_roots: Sequence[Path] = (),
        store: Path | None = None,
    ) -> None:
        self.home = home if home is not None else Path.home()
        self.root = root
        self.shared = self.home / ".agents" / "skills"
        self.store = (
            store
            if store is not None
            else self.home / ".local" / "share" / "skill-lookup" / "skills"
        )
        self.roots = tuple(
            dict.fromkeys(
                (self.root, *(p.expanduser() for p in extra_roots), self.shared, self.store)
            )
        )

    def _source_path(self, name: str) -> Path:
        path = Path(name).expanduser()
        if path.is_absolute():
            return path
        return next(
            (candidate for base in self.roots if (candidate := base / path).exists()),
            self.root / path,
        )

    def _expand(self, argument: str, *, search: bool) -> Iterator[tuple[str, Path]]:
        if argument not in self.aliases:
            yield argument, self._source_path(argument)
            return

        include_available = False
        if argument == "ko-writing":
            core = self._source_path(self.writing_core)
            if core.is_file():
                yield self.writing_core, core
                if not search:
                    return
                # Search and saved results also depend on deferred guides when installed.
                include_available = True

        for name in self.writing_guides:
            path = self._source_path(name)
            if (include_available or name == self.optional_writing_skill) and not path.exists():
                continue
            yield name, path

    def resolve(self, arguments: Iterable[str], *, search: bool = False) -> dict[Path, str]:
        # Resolve the full bundle before printing, including any missing references.
        sources: dict[Path, str] = {}
        for argument in arguments:
            for name, path in self._expand(argument, search=search):
                if not search and path.is_dir():
                    path = path / "SKILL.md"
                path = path.resolve(strict=True)
                if not (search and path.is_dir()) and (
                    not path.is_file() or path.suffix.lower() != ".md"
                ):
                    raise ValueError(f"Expected a Markdown file or skill directory: {path}")
                sources.setdefault(path, name)
        return sources

    @cached_property
    def _bases(self) -> tuple[tuple[Path, ...], Path]:
        # Resolve Windows short names and symlinks once per command.
        return tuple(base.resolve() for base in self.roots), self.home.resolve()

    def compact_target(self, path: Path) -> str:
        target = path.parent if path.name == "SKILL.md" else path
        bases, home = self._bases
        candidates = [
            target.relative_to(base).as_posix() for base in bases if target.is_relative_to(base)
        ]
        if path.name == "SKILL.md":
            candidates.append(target.name)
        # An alias or a higher-priority skill may shadow the obvious short name.
        for candidate in dict.fromkeys(candidates):
            if (
                candidate.startswith(("-", "~"))
                or candidate in self.aliases
                or candidate
                in {
                    "remember",
                    "recall",
                    "install",
                    "update",
                    "remove",
                    "list",
                    "verify",
                    "pin",
                    "search",
                    "migrate",
                    "load",
                    "unload",
                    "active",
                    "audit",
                    "bootstrap",
                    "profile",
                }
            ):
                continue
            try:
                if path in self.resolve([candidate]):
                    return candidate
            except OSError, ValueError:
                pass
        if target.is_relative_to(home):
            return "~/" + target.relative_to(home).as_posix()
        return str(target)

    def scan(self, roots: Sequence[Path]) -> dict[str, Signature]:
        # Dict order is the tie breaker for equal scores, even across overlapping roots.
        versions: dict[str, Signature] = {}
        pending = [os.path.realpath(root) for root in reversed(roots or self.roots)]
        visited: set[tuple[int, int] | str] = set()
        while pending:
            directory = pending.pop()
            try:
                info = os.stat(directory)
                identity = (
                    (info.st_dev, info.st_ino) if info.st_ino else os.path.realpath(directory)
                )
                if identity in visited:
                    continue
                visited.add(identity)
                children = []
                with os.scandir(directory) as entries:
                    for entry in entries:
                        if entry.name in self.ignored_directories:
                            continue
                        try:
                            path = (
                                os.path.realpath(entry.path) if entry.is_symlink() else entry.path
                            )
                            if entry.is_dir():
                                children.append(path)
                            elif (
                                entry.name == "SKILL.md"
                                and entry.is_file()
                                and path not in versions
                            ):
                                # On Windows, DirEntry.stat() leaves st_dev/st_ino as 0; use os.stat.
                                stat_result = (
                                    os.stat(path)
                                    if os.name == "nt"
                                    else entry.stat(follow_symlinks=True)
                                )
                                versions[path] = signature(stat_result)
                        except OSError:
                            continue
                pending.extend(sorted(children, reverse=True))
            except OSError:
                continue

        return versions

    @staticmethod
    def _header(stream: BinaryIO) -> Iterator[str]:
        # A malformed skill must not cause discovery to read an unbounded document.
        limit = 64 * 1024
        yield stream.readline(256).decode("utf-8", errors="replace")
        while stream.tell() < limit:
            raw = stream.readline(limit - stream.tell())
            if not raw:
                break
            yield raw.decode("utf-8", errors="replace")

    def metadata(self, source: Source) -> Skill:
        with source.path.open("rb") as stream:
            skill = Skill.from_lines(source.path, self._header(stream))
            if signature(source.path.stat()) != source.signature:
                raise OSError(f"Source changed during lookup: {source.path}. Retry.")
            return skill

    @contextmanager
    def open_document(self, path: Path) -> Generator[OpenDocument]:
        with path.open("rb") as stream:
            yield OpenDocument(path, stream)

    def versions(self, paths: Iterable[Path]) -> list[Source]:
        sources: dict[Path, Signature] = {}
        for path in paths:
            if not path.is_dir():
                sources[path] = path_signature(path)
                continue
            for folder, directories, filenames in path.walk():
                directories[:] = [d for d in directories if d not in self.ignored_directories]
                for name in filenames:
                    if name.lower().endswith(".md"):
                        file = folder / name
                        if file.is_file():
                            sources[file.resolve()] = path_signature(file)
        return [Source(path, version) for path, version in sources.items()]

    def read_version(self, source: Source) -> Markdown:
        with source.path.open(encoding="utf-8") as stream:
            body = stream.read()
            if signature(os.fstat(stream.fileno())) != source.signature:
                raise OSError("Source changed during indexing. Retry.")
            return Markdown(body)
