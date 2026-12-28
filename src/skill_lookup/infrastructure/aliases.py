"""Optional, user-defined bundles of skill names and Markdown paths."""

from pathlib import Path
from typing import NamedTuple
lazy import json


class SkillAlias(NamedTuple):
    paths: tuple[str, ...]
    optional: tuple[str, ...]
    prefer: str | None


def _paths(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(p, str) and p.strip() for p in value):
        raise ValueError("Expected a list of nonempty paths")
    return tuple(value)


def load_aliases(path: Path) -> frozendict[str, SkillAlias]:
    """Read one consistent snapshot per lookup, including in long-running API clients."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return frozendict()
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Expected an object mapping alias names to bundles")
        aliases = {}
        for name, spec in data.items():
            if not name.strip() or name.startswith(("-", "~")) or "/" in name or "\\" in name:
                raise ValueError(f"Invalid alias name {name!r}")
            if not isinstance(spec, dict) or spec.keys() - {"paths", "optional", "prefer"}:
                raise ValueError(f"Invalid fields for alias {name!r}")
            paths = _paths(spec.get("paths"))
            if not paths:
                raise ValueError(f"Alias {name!r} requires at least one path")
            prefer = spec.get("prefer")
            if prefer is not None and (not isinstance(prefer, str) or not prefer.strip()):
                raise ValueError(f"Invalid preferred path for alias {name!r}")
            aliases[name] = SkillAlias(paths, _paths(spec.get("optional", [])), prefer)
        return frozendict(aliases)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error
