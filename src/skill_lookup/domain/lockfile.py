"""Lockfile and deterministic content-hashing models for managed skills."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
lazy import hashlib

LOCKFILE_VERSION = 1


@dataclass(frozen=True)
class LockedSkill:
    name: str
    source_url: str
    skill_path: str
    ref: str
    commit: str
    pinned: bool
    tree_sha256: str
    files: Mapping[str, str]
    installed_at: str
    updated_at: str
    has_scripts: bool = False
    capabilities: tuple[str, ...] = ()
    allowed_tools: tuple[str, ...] = ()
    description_sha256: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "source_url": self.source_url,
            "skill_path": self.skill_path,
            "ref": self.ref,
            "commit": self.commit,
            "pinned": self.pinned,
            "tree_sha256": self.tree_sha256,
            "files": dict(sorted(self.files.items())),
            "installed_at": self.installed_at,
            "updated_at": self.updated_at,
            "has_scripts": self.has_scripts,
            "capabilities": list(self.capabilities),
            "allowed_tools": list(self.allowed_tools),
            "description_sha256": self.description_sha256,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LockedSkill:
        return cls(
            name=str(data["name"]),
            source_url=str(data["source_url"]),
            skill_path=str(data["skill_path"]),
            ref=str(data["ref"]),
            commit=str(data["commit"]),
            pinned=bool(data.get("pinned", False)),
            tree_sha256=str(data["tree_sha256"]),
            files=frozendict({str(k): str(v) for k, v in dict(data.get("files", {})).items()}),
            installed_at=str(data["installed_at"]),
            updated_at=str(data["updated_at"]),
            has_scripts=bool(data.get("has_scripts", False)),
            capabilities=tuple(str(c) for c in data.get("capabilities", ())),
            allowed_tools=tuple(str(t) for t in data.get("allowed_tools", ())),
            description_sha256=str(data.get("description_sha256", "")),
        )


@dataclass
class Lockfile:
    version: int = LOCKFILE_VERSION
    skills: dict[str, LockedSkill] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "skills": {name: skill.to_dict() for name, skill in sorted(self.skills.items())},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Lockfile:
        version = int(data.get("version", LOCKFILE_VERSION))
        raw_skills = data.get("skills", {})
        skills = {name: LockedSkill.from_dict(entry) for name, entry in raw_skills.items()}
        return cls(version=version, skills=skills)


def hash_skill_tree(root: Path) -> tuple[str, frozendict[str, str]]:
    """Compute a deterministic SHA-256 tree digest and per-file digests."""
    resolved_root = root.resolve(strict=True)
    files: dict[str, str] = {}
    pending = [resolved_root]

    while pending:
        current = pending.pop()
        subdirs: list[Path] = []
        with os.scandir(current) as entries:
            for entry in entries:
                if entry.name == ".git":
                    continue
                path = Path(entry.path)
                if entry.is_symlink():
                    target = path.resolve()
                    if not target.is_relative_to(resolved_root):
                        raise ValueError(f"Symlink escapes skill root: {path}")
                    continue
                if entry.is_dir(follow_symlinks=False):
                    subdirs.append(path)
                elif entry.is_file(follow_symlinks=False):
                    rel = path.relative_to(resolved_root).as_posix()
                    with path.open("rb") as stream:
                        files[rel] = hashlib.file_digest(stream, "sha256").hexdigest()
        pending.extend(subdirs)

    tree_hasher = hashlib.sha256()
    for rel, digest in sorted(files.items()):
        tree_hasher.update(f"{rel}:{digest}\n".encode())
    return tree_hasher.hexdigest(), frozendict(files)
