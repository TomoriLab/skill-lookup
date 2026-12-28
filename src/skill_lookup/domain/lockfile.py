"""Lockfile and deterministic content-hashing models for managed skills."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Final, TypedDict
lazy import hashlib
lazy from collections.abc import Mapping

LOCKFILE_VERSION: Final = 1


class LockedSkillData(TypedDict, total=False):
    name: str
    source_url: str
    skill_path: str
    ref: str
    commit: str
    pinned: bool
    tree_sha256: str
    files: dict[str, str]
    installed_at: str
    updated_at: str
    has_scripts: bool
    capabilities: list[str]
    allowed_tools: list[str]
    description_sha256: str
    includes: list[str]


class LockfileData(TypedDict):
    version: int
    skills: dict[str, LockedSkillData]


@dataclass(frozen=True, slots=True)
class LockedSkill:
    """Immutable lockfile record pinning a skill's provenance, hashes, and capabilities.

    Attributes:
        name: Installed skill directory name.
        source_url: Normalized Git URL or local path from which the skill was installed.
        skill_path: Repository-relative directory containing ``SKILL.md`` (or ``.``).
        ref: Requested Git branch, tag, commit, or ``local``.
        commit: Pinned 40-character Git commit SHA or ``local``.
        pinned: Whether ``update`` skips this skill unless forced.
        tree_sha256: Deterministic SHA-256 digest over all sorted ``(path, file_sha256)`` pairs.
        files: Immutable mapping of POSIX relative paths to SHA-256 hex digests.
        installed_at: ISO-8601 UTC timestamp of initial installation.
        updated_at: ISO-8601 UTC timestamp of the latest update.
        has_scripts: Whether the skill contains executable scripts.
        capabilities: Sorted inferred capability tags recorded at install/update time.
        allowed_tools: Tools declared via ``allowed-tools`` in ``SKILL.md``.
        description_sha256: SHA-256 digest of the ``SKILL.md`` description field.
        includes: Repository-to-skill resource mappings reused for updates.
    """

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
    includes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        # A frozen record must also own an immutable snapshot of caller-supplied hashes.
        object.__setattr__(self, "files", frozendict(self.files))

    def to_dict(self) -> LockedSkillData:
        data: LockedSkillData = {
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
        if self.includes:
            data["includes"] = list(self.includes)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> LockedSkill:
        includes = data.get("includes", [])
        if not isinstance(includes, list) or not all(isinstance(item, str) for item in includes):
            raise ValueError("Expected a list of include mappings in skills.lock.json")
        raw_files = data.get("files")
        files_map = (
            {str(k): str(v) for k, v in raw_files.items()} if isinstance(raw_files, Mapping) else {}
        )
        raw_caps = data.get("capabilities")
        caps = tuple(str(c) for c in raw_caps) if isinstance(raw_caps, list | tuple) else ()
        raw_tools = data.get("allowed_tools")
        tools = tuple(str(t) for t in raw_tools) if isinstance(raw_tools, list | tuple) else ()
        return cls(
            name=str(data["name"]),
            source_url=str(data["source_url"]),
            skill_path=str(data["skill_path"]),
            ref=str(data["ref"]),
            commit=str(data["commit"]),
            pinned=bool(data.get("pinned", False)),
            tree_sha256=str(data["tree_sha256"]),
            files=files_map,
            installed_at=str(data["installed_at"]),
            updated_at=str(data["updated_at"]),
            has_scripts=bool(data.get("has_scripts", False)),
            capabilities=caps,
            allowed_tools=tools,
            description_sha256=str(data.get("description_sha256", "")),
            includes=tuple(includes),
        )


@dataclass(slots=True)
class Lockfile:
    """Top-level ``skills.lock.json`` container mapping skill names to :class:`LockedSkill`."""

    version: int = LOCKFILE_VERSION
    skills: dict[str, LockedSkill] = field(default_factory=dict)

    def to_dict(self) -> LockfileData:
        return {
            "version": self.version,
            "skills": {name: skill.to_dict() for name, skill in sorted(self.skills.items())},
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Lockfile:
        raw_version = data.get("version", LOCKFILE_VERSION)
        version = raw_version if isinstance(raw_version, int) else LOCKFILE_VERSION
        raw_skills = data.get("skills")
        skills: dict[str, LockedSkill] = {}
        if isinstance(raw_skills, Mapping):
            for name, entry in raw_skills.items():
                if isinstance(entry, Mapping):
                    skills[str(name)] = LockedSkill.from_dict(entry)
        return cls(version=version, skills=skills)


def file_sha256(stream: BinaryIO) -> str:
    """Hash a regular file without allocating a large streaming buffer for small inputs."""
    digest = hashlib.sha256()
    while block := stream.read(64 * 1024):
        digest.update(block)
    return digest.hexdigest()


def hash_skill_tree(root: Path) -> tuple[str, frozendict[str, str]]:
    """Compute a deterministic SHA-256 tree digest and per-file digests.

    Args:
        root: Skill directory to hash.

    Returns:
        A 2-tuple of ``(tree_sha256, files)`` using streaming SHA-256.

    Raises:
        ValueError: If any symlink inside ``root`` resolves outside the skill directory.
    """
    resolved_root = root.resolve(strict=True)
    files: dict[str, str] = {}
    pending = [(str(resolved_root), "")]

    while pending:
        current, prefix = pending.pop()
        with os.scandir(current) as entries:
            for entry in entries:
                if entry.name == ".git":
                    continue
                if entry.is_symlink():
                    path = Path(entry.path)
                    target = path.resolve()
                    if not target.is_relative_to(resolved_root):
                        raise ValueError(f"Symlink escapes skill root: {path}")
                    continue
                if entry.is_dir(follow_symlinks=False):
                    pending.append((entry.path, prefix + entry.name + "/"))
                elif entry.is_file(follow_symlinks=False):
                    with open(entry.path, "rb") as stream:
                        files[prefix + entry.name] = file_sha256(stream)

    tree_hasher = hashlib.sha256()
    for rel, digest in sorted(files.items()):
        tree_hasher.update(f"{rel}:{digest}\n".encode())
    return tree_hasher.hexdigest(), frozendict(files)
