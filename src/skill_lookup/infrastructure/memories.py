"""Persist observations and build the key search index only when requested."""

import json
import sqlite3
from collections.abc import Generator
from pathlib import Path
from typing import Literal

from skill_lookup.domain.memory import Dependencies, Fingerprint, Memory
from skill_lookup.infrastructure.database import connect, literal_match


def _has_table(db: sqlite3.Connection, name: str) -> bool:
    return (
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
        is not None
    )


class SQLiteMemoryStore:
    def __init__(self, database: Path, repo: Path) -> None:
        self.database = database
        self.repo = str(repo)

    def save(self, memory: Memory) -> None:
        dependencies = memory.dependencies
        with connect(self.database) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS memories (repo TEXT, key TEXT, files TEXT, "
                "skills TEXT, context TEXT, digest TEXT, result TEXT, evidence TEXT, "
                "PRIMARY KEY (repo, key))"
            )
            db.execute(
                "INSERT INTO memories(repo,key,files,skills,context,digest,result,evidence) "
                "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(repo,key) DO UPDATE SET "
                "files=excluded.files, skills=excluded.skills, context=excluded.context, "
                "digest=excluded.digest, result=excluded.result, evidence=excluded.evidence",
                (
                    self.repo,
                    memory.key,
                    json.dumps(dependencies.files),
                    json.dumps(dependencies.skills),
                    json.dumps(dependencies.context),
                    memory.fingerprint,
                    memory.result,
                    memory.evidence,
                ),
            )
            if _has_table(db, "memory_search"):
                (rowid,) = db.execute(
                    "SELECT rowid FROM memories WHERE repo=? AND key=?", (self.repo, memory.key)
                ).fetchone()
                db.execute("DELETE FROM memory_search WHERE rowid=?", (rowid,))
                db.execute(
                    "INSERT INTO memory_search(rowid,key,result,evidence) VALUES (?,?,?,?)",
                    (rowid, memory.key, memory.result, memory.evidence),
                )

    def _search(self, db: sqlite3.Connection, query: str) -> sqlite3.Cursor:
        if not _has_table(db, "memory_search"):
            db.execute("BEGIN IMMEDIATE")
            if not _has_table(db, "memory_search"):
                db.execute("CREATE VIRTUAL TABLE memory_search USING fts5(key, result, evidence)")
                db.execute(
                    "INSERT INTO memory_search(rowid,key,result,evidence) "
                    "SELECT rowid,key,result,evidence FROM memories"
                )
            db.commit()
        return db.execute(
            "SELECT m.* FROM memory_search JOIN memories AS m ON m.rowid=memory_search.rowid "
            "WHERE memory_search MATCH ? AND m.repo=? ORDER BY rank,m.key",
            (literal_match(query.split()), self.repo),
        )

    def candidates(self, text: str, *, search: bool) -> Generator[Memory]:
        if not self.database.is_file():
            return
        mode: Literal["rw", "ro"] = "rw" if search else "ro"
        with connect(self.database, mode) as db:
            if not _has_table(db, "memories"):
                return
            db.row_factory = sqlite3.Row
            rows = (
                self._search(db, text)
                if search
                else db.execute("SELECT * FROM memories WHERE repo=? AND key=?", (self.repo, text))
            )
            for row in rows:
                yield Memory(
                    row["key"],
                    Dependencies.collect(
                        json.loads(row["files"]),
                        json.loads(row["skills"]),
                        json.loads(row["context"]),
                    ),
                    Fingerprint(row["digest"]),
                    row["result"],
                    row["evidence"],
                )
