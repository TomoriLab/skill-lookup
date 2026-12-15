"""Hash declared repository inputs using the v1 memory format."""

import hashlib
import json
import os
from pathlib import Path

from skill_lookup.domain.memory import Dependencies, Fingerprint
from skill_lookup.infrastructure.files import SkillFiles, path_signature, signature

type FileDigest = tuple[int, str]
type SkillDigest = FileDigest | dict[str, SkillDigest]


def file_digest(path: Path) -> FileDigest:
    if not path.is_file():
        raise ValueError(f"Expected a regular file: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        initial = os.fstat(stream.fileno())
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if signature(initial) != path_signature(path):
        raise OSError(f"File changed during lookup: {path}")
    return initial.st_mode & 0o111, digest.hexdigest()


def skill_digest(path: Path, parents: tuple[Path, ...] = ()) -> SkillDigest:
    if not path.is_dir():
        return file_digest(path)
    directory = path.resolve(strict=True)
    if directory in parents:
        raise ValueError(f"Circular skill directory: {path}")
    # Include helpers and references even when the main Markdown is unchanged.
    return {
        child.name: skill_digest(child, (*parents, directory))
        for child in sorted(path.iterdir())
        if child.name not in {".git", "__pycache__"}
    }


class RepositoryInputs:
    def __init__(self, repo: Path, files: SkillFiles) -> None:
        self.repo = repo
        self.files = files

    def fingerprint(self, dependencies: Dependencies) -> Fingerprint:
        inputs: list[tuple[str, FileDigest | list[SkillDigest]]] = []
        for name in dependencies.files:
            path = (self.repo / name).resolve(strict=True)
            if Path(name).is_absolute() or not path.is_relative_to(self.repo):
                raise ValueError(f"Expected a path within the repository: {name}")
            inputs.append((name, file_digest(path)))
        for name in dependencies.skills:
            paths = self.files.resolve([name], search=True)
            inputs.append((name, [skill_digest(path) for path in paths]))
        return Fingerprint(hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest())
