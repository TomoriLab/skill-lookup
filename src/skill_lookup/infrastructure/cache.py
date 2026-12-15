"""Best-effort SQLite caches. Source files remain authoritative."""

import sqlite3
from collections.abc import Collection, Mapping
from itertools import batched
from pathlib import Path

from skill_lookup.application import Signature, Source
from skill_lookup.application.discovery import CachedSkill
from skill_lookup.domain.documents import Markdown
from skill_lookup.domain.skills import Skill
from skill_lookup.infrastructure.database import connect


class SQLiteCache:
    def __init__(self, database: Path) -> None:
        self.database = database

    def load_metadata(self, paths: Collection[str]) -> dict[str, CachedSkill]:
        # Bind only live paths in batches below SQLite's historical variable limit.
        if not paths:
            return {}
        result: dict[str, CachedSkill] = {}
        try:
            with connect(self.database, "ro", timeout=0.1) as db:
                for batch in batched(paths, 500, strict=False):
                    params = ",".join("?" for _ in batch)
                    rows = db.execute(
                        "SELECT path, signature, name, description FROM skill_metadata "
                        f"WHERE path IN ({params})",
                        batch,
                    )
                    for path, version, name, description in rows:
                        result[path] = CachedSkill(
                            Signature(version), Skill(path, name, description)
                        )
        except OSError, sqlite3.Error:
            return {}
        return result

    def save_metadata(self, changed: Mapping[Source, Skill]) -> None:
        try:
            with connect(self.database, timeout=0.1) as db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS skill_metadata("
                    "path TEXT PRIMARY KEY, signature TEXT, name TEXT, description TEXT)"
                )
                db.executemany(
                    "INSERT OR REPLACE INTO skill_metadata VALUES (?,?,?,?)",
                    (
                        (str(source.path), source.signature, skill.name, skill.description)
                        for source, skill in changed.items()
                    ),
                )
        except OSError, sqlite3.Error:
            pass

    def get_document(self, source: Source) -> Markdown | None:
        try:
            with connect(self.database, "ro") as db:
                row = db.execute(
                    "SELECT body FROM documents WHERE path=? AND signature=?",
                    (str(source.path), source.signature),
                ).fetchone()
                return Markdown(row[0]) if row else None
        except OSError, sqlite3.Error:
            return None

    def save_documents(self, documents: Mapping[Source, Markdown]) -> bool:
        try:
            with connect(self.database) as db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS documents (path TEXT PRIMARY KEY, "
                    "signature TEXT NOT NULL, body TEXT NOT NULL)"
                )
                db.executemany(
                    "INSERT OR REPLACE INTO documents VALUES (?,?,?)",
                    (
                        (str(source.path), source.signature, document.text)
                        for source, document in documents.items()
                    ),
                )
            return True
        except OSError, sqlite3.Error:
            return False
