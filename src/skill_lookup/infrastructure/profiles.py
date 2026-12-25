"""Atomic JSON persistence for agent profiles."""

import os
lazy import json
lazy import tempfile
lazy from pathlib import Path

from skill_lookup.domain.profiles import ProfileRegistry


class ProfileStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> ProfileRegistry:
        if not self.path.exists():
            return ProfileRegistry.defaults()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return ProfileRegistry.from_dict(data)

    def save(self, registry: ProfileRegistry) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(registry.to_dict(), indent=2, ensure_ascii=False) + "\n"
        fd, temp_name = tempfile.mkstemp(dir=self.path.parent, prefix=".profiles.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
            os.replace(temp_name, self.path)
        except Exception:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
            raise
