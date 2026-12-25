"""Agent profile models for decoupled skill directory resolution."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final, TypedDict
lazy from collections.abc import Mapping


class AgentProfileData(TypedDict):
    name: str
    skills_dir: str
    enabled: bool


class ProfilesData(TypedDict):
    version: int
    profiles: dict[str, AgentProfileData]


PROFILES_VERSION: Final = 1

DEFAULT_PROFILE_SPECS: Final[tuple[tuple[str, str], ...]] = (
    ("agents", "~/.agents/skills"),
    ("gemini", "~/.gemini/config/skills"),
    ("claude", "~/.claude/skills"),
    ("codex", "$CODEX_HOME/skills"),
    ("pi", "$PI_CODING_AGENT_DIR/skills"),
    ("choco-pi", "$CHOCO_PI_HOME/agent/skills"),
)

# Fallbacks used when the matching environment variable is not set.
_KNOWN_ENV_DEFAULTS: Final[dict[str, str]] = {
    "CODEX_HOME": ".codex",
    "PI_CODING_AGENT_DIR": ".pi/agent",
    "CHOCO_PI_HOME": ".choco-pi",
}


def expand_profile_path(raw: str, *, home: Path) -> Path:
    """Expand environment variables and leading tilde against the given home."""
    expanded = raw
    for variable, relative in _KNOWN_ENV_DEFAULTS.items():
        value = os.environ.get(variable, str(home / relative))
        expanded = expanded.replace(f"${{{variable}}}", value).replace(f"${variable}", value)
    expanded = os.path.expandvars(expanded)
    if expanded == "~":
        return home
    if expanded.startswith("~/") or expanded.startswith("~\\"):
        return home / expanded[2:]
    return Path(expanded)


@dataclass(frozen=True, slots=True)
class AgentProfile:
    """Named agent profile binding a logical target to its skill discovery directory.

    Attributes:
        name: Profile identifier (e.g. ``gemini``, ``claude``, ``cursor``).
        skills_dir: Raw path template supporting ``~`` and environment variables.
        enabled: Whether this profile is included when targeting ``all``.
    """

    name: str
    skills_dir: str
    enabled: bool = True

    def resolved_dir(self, *, home: Path) -> Path:
        return expand_profile_path(self.skills_dir, home=home)

    def to_dict(self) -> AgentProfileData:
        return {
            "name": self.name,
            "skills_dir": self.skills_dir,
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> AgentProfile:
        return cls(
            name=str(data["name"]),
            skills_dir=str(data["skills_dir"]),
            enabled=bool(data.get("enabled", True)),
        )


@dataclass(slots=True)
class ProfileRegistry:
    """Registry of configured :class:`AgentProfile` entries for dynamic path resolution."""

    profiles: dict[str, AgentProfile]
    version: int = PROFILES_VERSION

    @classmethod
    def defaults(cls) -> ProfileRegistry:
        return cls(
            profiles={
                name: AgentProfile(name=name, skills_dir=path)
                for name, path in DEFAULT_PROFILE_SPECS
            }
        )

    def resolve_dirs(self, target: str, *, home: Path) -> tuple[Path, ...]:
        if target == "all":
            return tuple(
                profile.resolved_dir(home=home)
                for profile in self.profiles.values()
                if profile.enabled
            )
        profile = self.profiles.get(target)
        if profile is None:
            available = ", ".join(sorted(self.profiles))
            raise ValueError(f"Unknown profile '{target}'. Available: {available}, all")
        return (profile.resolved_dir(home=home),)

    def to_dict(self) -> ProfilesData:
        return {
            "version": self.version,
            "profiles": {
                name: profile.to_dict() for name, profile in sorted(self.profiles.items())
            },
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> ProfileRegistry:
        raw_version = data.get("version", PROFILES_VERSION)
        version = raw_version if isinstance(raw_version, int) else PROFILES_VERSION
        raw_profiles = data.get("profiles")
        profiles: dict[str, AgentProfile] = {}
        if isinstance(raw_profiles, Mapping):
            for name, entry in raw_profiles.items():
                if isinstance(entry, Mapping):
                    profiles[str(name)] = AgentProfile.from_dict(entry)
        return cls(profiles=profiles, version=version)
