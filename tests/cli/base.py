import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


class LookupCLI(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.skills = self.home / "codex" / "skills"
        self.shared = self.home / ".agents" / "skills"
        self.cache = self.home / "cache"
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "CODEX_HOME": str(self.skills.parent),
            "SKILL_LOOKUP_DIRS": "",
            "XDG_CACHE_HOME": str(self.cache),
            "XDG_DATA_HOME": str(self.home / ".local" / "share"),
            "PYTHONIOENCODING": "utf-8",
        }
        binary = os.environ.get("SKILL_LOOKUP_BIN")
        self.command = [binary] if binary else [sys.executable, "-m", "skill_lookup"]

    def lookup(self, *arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*self.command, *arguments],
            cwd=self.home,
            env=self.env,
            capture_output=True,
            encoding="utf-8",
            check=check,
        )

    def document(self, path: Path, body: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return path

    def tables(self) -> set[str]:
        database = self.cache / "codex-skill-lookup" / "v1.sqlite3"
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
            return {name for (name,) in db.execute("SELECT name FROM sqlite_master")}

    def require_trigram(self) -> None:
        with closing(sqlite3.connect(":memory:")) as db:
            try:
                db.execute("CREATE VIRTUAL TABLE probe USING fts5(body, tokenize='trigram')")
            except sqlite3.OperationalError as error:
                self.skipTest(f"SQLite FTS5 trigram tokenizer unavailable: {error}")
