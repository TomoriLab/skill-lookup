"""Local filesystem and SQLite implementations of the application interfaces."""

import os
from pathlib import Path


def skill_store(home: Path | None = None) -> Path:
    """Resolve the shared store, keeping an explicit home independent of XDG settings."""
    if home is None:
        data_home = Path(os.environ.get("XDG_DATA_HOME", "~/.local/share")).expanduser()
    else:
        data_home = home / ".local" / "share"
    return data_home / "skill-lookup" / "skills"
