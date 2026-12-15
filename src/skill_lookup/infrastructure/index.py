"""FTS5 passage search with a versioned index and an in-memory fallback."""

import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from pathlib import Path

from skill_lookup.application import Source
from skill_lookup.domain.documents import Markdown, Passage
from skill_lookup.infrastructure.database import connect, literal_match

type Sections = tuple[tuple[str, str], ...]


class SQLitePassageIndex:
    def __init__(self, database: Path) -> None:
        self.database = database

    def search(
        self, sources: Sequence[Source], terms: tuple[str, ...], load: Callable[[Source], Markdown]
    ) -> list[Passage]:
        scope = _Scope(sources)
        previous: dict[str, str] = {}
        try:
            with connect(self.database, "ro") as db:
                db.execute("BEGIN")
                scope.prepare(db)
                previous = scope.indexed(db)
                if previous == scope.versions:
                    return scope.query(db, terms)
        except OSError, sqlite3.Error:
            pass

        # Read and parse outside the writer transaction. Source failures must propagate.
        updates = {
            str(source.path): tuple(load(source).passages())
            for source in sources
            if previous.get(str(source.path)) != source.signature
        }
        try:
            with connect(self.database) as db:
                scope.update(db, previous, updates)
                return scope.query(db, terms)
        except OSError, sqlite3.Error:
            for source in sources:
                path = str(source.path)
                if path not in updates:
                    updates[path] = tuple(load(source).passages())
            with closing(sqlite3.connect(":memory:")) as db:
                scope.update(db, {}, updates)
                return scope.query(db, terms)


class _Scope:
    def __init__(self, sources: Sequence[Source]) -> None:
        self.versions = {str(source.path): source.signature for source in sources}
        self.keys = tuple(self.versions) if len(self.versions) <= 500 else ()
        self.params = ",".join("?" for _ in self.keys) or "SELECT path FROM selected_sources"

    def prepare(self, db: sqlite3.Connection) -> None:
        # Keep one global FTS ranking even when the path list exceeds SQLite's bind limit.
        if not self.keys:
            db.execute("CREATE TEMP TABLE selected_sources(path TEXT PRIMARY KEY) WITHOUT ROWID")
            db.executemany("INSERT INTO selected_sources VALUES (?)", ((p,) for p in self.versions))

    def indexed(self, db: sqlite3.Connection) -> dict[str, str]:
        # Older entries can classify a BOM-prefixed first heading as a preamble.
        return {
            path: version.removeprefix("bom1:")
            for path, version in db.execute(
                f"SELECT path, signature FROM search_sources WHERE path IN ({self.params})",
                self.keys,
            )
            if version.startswith("bom1:")
        }

    def update(
        self, db: sqlite3.Connection, previous: dict[str, str], updates: dict[str, Sections]
    ) -> None:
        db.execute("BEGIN IMMEDIATE")
        self.prepare(db)
        db.execute(
            "CREATE TABLE IF NOT EXISTS search_sources(path TEXT PRIMARY KEY, signature TEXT NOT NULL)"
        )
        db.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5("
            "path UNINDEXED, heading, body, tokenize='trigram')"
        )
        existing = self.indexed(db)
        for path, version in self.versions.items():
            if existing.get(path) == version:
                continue
            if existing.get(path) != previous.get(path):
                # Avoid replacing a concurrent writer's snapshot with an older one.
                raise sqlite3.OperationalError("Concurrent index update")

            db.execute("DELETE FROM passages WHERE path=?", (path,))
            db.executemany(
                "INSERT INTO passages VALUES (?,?,?)",
                ((path, title, content) for title, content in updates[path]),
            )
            db.execute(
                "INSERT OR REPLACE INTO search_sources VALUES (?,?)",
                (path, "bom1:" + version),
            )

    def query(self, db: sqlite3.Connection, terms: tuple[str, ...]) -> list[Passage]:
        conditions = [f"path IN ({self.params})"]
        values = list(self.keys)
        long_terms = [term for term in terms if len(term) >= 3]
        if long_terms:
            conditions.append("passages MATCH ?")
            values.append(literal_match(long_terms))
        for term in terms:
            if len(term) < 3:
                conditions.append("instr(lower(heading || ' ' || body), ?) > 0")
                values.append(term)
        rank = "bm25(passages,0,4,1)," if long_terms else ""
        sql = (
            "SELECT path,heading,body FROM passages WHERE "
            + " AND ".join(conditions)
            + " ORDER BY "
            + rank
            + "path,heading,rowid LIMIT 3"
        )
        return [Passage(Path(path), title, body) for path, title, body in db.execute(sql, values)]
