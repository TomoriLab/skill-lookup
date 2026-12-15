"""Shared SQLite connection and literal full-text query handling."""

import sqlite3
from collections.abc import Generator, Iterable
from contextlib import closing, contextmanager, suppress
from pathlib import Path
from typing import Literal


@contextmanager
def connect(
    path: Path, mode: Literal["ro", "rw", "rwc"] = "rwc", *, timeout: float = 5.0
) -> Generator[sqlite3.Connection]:
    if mode == "rwc":
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Create private caches without changing the process-wide umask in worker threads.
        with suppress(FileExistsError):
            path.touch(mode=0o600, exist_ok=False)
    uri = path.absolute().as_uri() + "?mode=" + mode
    with closing(sqlite3.connect(uri, uri=True, timeout=timeout)) as connection, connection:
        yield connection


def literal_match(terms: Iterable[str]) -> str:
    return " AND ".join('"' + term.replace('"', '""') + '"' for term in terms)
