"""Stage user-selected resources before auditing the assembled skill."""

from collections.abc import Sequence
from pathlib import Path
lazy import shutil


def _relative_path(root: Path, value: str) -> Path:
    # Use the same repository-relative syntax on every platform.
    path = root
    for part in value.split("/"):
        if (
            not part
            or part.casefold() == ".git"
            or part.endswith((".", " "))
            or "\\" in part
            or ":" in part
            or "\0" in part
        ):
            raise ValueError(f"Invalid relative include path: {value!r}")
        path /= part
        if path.is_symlink() or path.is_junction():
            raise ValueError(f"Include paths cannot traverse links: {value!r}")
    return path


def _copy_resource(source: Path, target: Path) -> None:
    if source.is_dir():
        target.mkdir()
        for entry in source.iterdir():
            # Validate descendants too, including links nested inside a selected directory.
            child = _relative_path(source, entry.name)
            _copy_resource(child, target / entry.name)
    elif source.is_file():
        shutil.copy2(source, target)
    else:
        raise ValueError(f"Expected a regular file or directory for include: {source}")


def stage_includes(checkout: Path, staged: Path, includes: Sequence[str]) -> None:
    """Apply explicit SOURCE=DEST mappings only within the temporary skill tree."""
    destinations: set[Path] = set()
    for spec in includes:
        src, separator, dst = spec.partition("=")
        if not separator or not src or not dst:
            raise ValueError(f"Expected --include SOURCE=DEST, got {spec!r}")
        source = _relative_path(checkout, src)
        target = _relative_path(staged, dst)
        key = Path(dst.casefold())
        if key.parts[0] == "skill.md":
            raise ValueError("Includes cannot replace SKILL.md")
        if any(key.is_relative_to(prev) or prev.is_relative_to(key) for prev in destinations):
            raise ValueError(f"Overlapping include destination: {dst}")
        destinations.add(key)
        if target.is_dir():
            raise ValueError(f"Include destination is an existing directory: {dst}")
        if target.resolve().is_relative_to(source.resolve()):
            raise ValueError(f"Cannot copy an include into itself: {spec!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        # A repository may ship a regular placeholder file for a shared directory.
        if target.is_file():
            target.unlink()
        _copy_resource(source, target)
