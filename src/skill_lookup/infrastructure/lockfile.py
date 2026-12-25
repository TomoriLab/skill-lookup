"""Atomic JSON lockfile persistence for managed skills."""

import os
lazy import json
lazy import tempfile
lazy from pathlib import Path

from skill_lookup.domain.lockfile import Lockfile


class LockfileStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> Lockfile:
        if not self.path.exists():
            return Lockfile()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return Lockfile.from_dict(data)

    def save(self, lockfile: Lockfile) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(lockfile.to_dict(), indent=2, ensure_ascii=False) + "\n"
        fd, temp_name = tempfile.mkstemp(
            dir=self.path.parent, prefix=".skills.lock.", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
            os.replace(temp_name, self.path)
        except Exception:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
            raise
