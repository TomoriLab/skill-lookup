import asyncio
import contextlib
import os
import sqlite3
import sys
import sysconfig
import threading
from collections.abc import Generator
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from skill_lookup.api import AsyncSkillLookup
from skill_lookup.application import Signature
from skill_lookup.domain.memory import Dependencies
from skill_lookup.infrastructure.files import OpenDocument, SkillFiles


class AsyncLookupTests(IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.root = self.home / "skills"
        self.database = self.home / "cache" / "v1.sqlite3"
        self.client = AsyncSkillLookup(
            home=self.home, root=self.root, database=self.database, max_concurrency=2
        )
        for name in ("alpha", "beta", "gamma", "delta"):
            path = self.root / name / "SKILL.md"
            path.parent.mkdir(parents=True)
            path.write_text(
                f"---\nname: {name}\n---\n# Usage\n{name} example\n", encoding="utf-8", newline="\n"
            )

    async def test_default_reads_overlap_off_loop_and_preserve_order(self) -> None:
        owner = threading.get_ident()
        gate = threading.Barrier(2, timeout=5)
        lock = threading.Lock()
        workers: set[int] = set()
        active = peak = 0
        original = SkillFiles.open_document

        @contextlib.contextmanager
        def overlap(files: SkillFiles, path: Path) -> Generator[OpenDocument]:
            nonlocal active, peak
            with lock:
                workers.add(threading.get_ident())
                active += 1
                peak = max(peak, active)
            try:
                gate.wait()
                with original(files, path) as document:
                    yield document
            finally:
                with lock:
                    active -= 1

        with patch.object(SkillFiles, "open_document", overlap):
            readings = await self.client.read("gamma", "alpha", "beta", "delta", "alpha")
        self.assertEqual([r.name for r in readings], ["gamma", "alpha", "beta", "delta"])
        self.assertNotIn(owner, workers)
        self.assertEqual(peak, 2)
        self.assertEqual([r.status for r in readings], ["refreshed"] * 4)
        (cached,) = await self.client.read("alpha", section="Usage")
        self.assertEqual((cached.status, cached.text), ("hit", "# Usage\nalpha example\n"))
        if os.name == "posix":
            self.assertEqual(self.database.stat().st_mode & 0o077, 0)

    async def test_sections_preserve_source_line_endings_before_and_after_caching(self) -> None:
        for name, newline in (("alpha", "\n"), ("beta", "\r\n")):
            with self.subTest(newline=newline):
                path = self.root / name / "SKILL.md"
                section = f"# Usage{newline}{name} example{newline}"
                path.write_bytes(f"intro{newline}{section}# Next{newline}".encode())
                for status in ("refreshed", "hit"):
                    (reading,) = await self.client.read(name, section="Usage")
                    self.assertEqual((reading.status, reading.text), (status, section))

    async def test_concurrent_operations_share_no_sqlite_connection(self) -> None:
        source = self.home / "source"
        source.write_text("input", encoding="utf-8")
        dependencies = Dependencies.collect(["source"], ["alpha"])
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(
                self.client.remember("one", dependencies, "result", "proof", repo=self.home)
            )
            tasks.create_task(
                self.client.remember("two", dependencies, "result", "proof", repo=self.home)
            )
            found = tasks.create_task(self.client.find("alpha"))
            readings = tasks.create_task(self.client.read("alpha", "beta"))
        self.assertEqual([s.name for s in found.result().skills], ["alpha"])
        self.assertEqual(len(readings.result()), 2)
        result = await self.client.recall("one", repo=self.home)
        self.assertIsNotNone(result)
        self.assertEqual(
            await self.client.search_memories("result", repo=self.home), ["one", "two"]
        )
        source.write_text("changed", encoding="utf-8")
        self.assertIsNone(await self.client.recall("one", repo=self.home))
        if sysconfig.get_config_var("Py_GIL_DISABLED") and os.environ.get("PYTHON_GIL") != "1":
            self.assertFalse(sys._is_gil_enabled())

    async def test_search_and_multi_query_discovery_reuse_a_single_scan(self) -> None:
        with patch.object(SkillFiles, "scan", autospec=True, side_effect=SkillFiles.scan) as scan:
            reports = await self.client.find_many(["beta", "gamma", "missing"])
        self.assertEqual(scan.call_count, 1)
        self.assertEqual([[s.name for s in r.skills] for r in reports], [["beta"], ["gamma"], []])
        search = await self.client.search("beta example", "beta")
        self.assertEqual([hit.heading for hit in search.passages], ["Usage"])

    async def test_validation_and_worker_errors_retain_their_public_type(self) -> None:
        with self.assertRaises(ValueError):
            AsyncSkillLookup(max_concurrency=0)
        with self.assertRaises(FileNotFoundError):
            await self.client.read("alpha", "missing")
        self.assertFalse(self.database.exists())
        with self.assertRaisesRegex(ValueError, "Heading not found"):
            await self.client.read("alpha", section="Missing")

    async def test_cancellation_leaves_the_client_usable(self) -> None:
        entered = asyncio.Event()
        resume = threading.Event()
        loop = asyncio.get_running_loop()
        original = SkillFiles.scan

        def block(files: SkillFiles, roots: tuple[Path, ...]) -> dict[str, Signature]:
            loop.call_soon_threadsafe(entered.set)
            if not resume.wait(5):
                raise TimeoutError("Test did not release discovery")
            return original(files, roots)

        with patch.object(SkillFiles, "scan", block):
            task = asyncio.create_task(self.client.find("alpha"))
            try:
                await asyncio.wait_for(entered.wait(), 5)
                task.cancel()
            finally:
                resume.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual((await self.client.find("beta")).skills[0].name, "beta")

    async def test_repeated_cancellation_does_not_release_a_running_worker(self) -> None:
        client = AsyncSkillLookup(
            home=self.home, root=self.root, database=self.database, max_concurrency=1
        )
        loop = asyncio.get_running_loop()
        entered = asyncio.Event()
        release = threading.Event()
        original = SkillFiles.scan

        def block(files: SkillFiles, roots: tuple[Path, ...]) -> dict[str, Signature]:
            loop.call_soon_threadsafe(entered.set)
            if not release.wait(5):
                raise TimeoutError("Worker was not released")
            return original(files, roots)

        with patch.object(SkillFiles, "scan", block):
            task = asyncio.create_task(client.find("alpha"))
            try:
                await asyncio.wait_for(entered.wait(), 5)
                task.cancel()
                await asyncio.sleep(0)
                task.cancel()
                for _ in range(5):
                    await asyncio.sleep(0)
                self.assertFalse(task.done())
            finally:
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await task
        self.assertEqual((await client.find("gamma")).skills[0].name, "gamma")

    async def test_a_bundle_refreshes_in_one_transaction_and_cache_hits_do_not_write(self) -> None:
        connect = sqlite3.connect
        commits: list[str] = []
        lock = threading.Lock()

        def trace(statement: str) -> None:
            if statement == "COMMIT":
                with lock:
                    commits.append(statement)

        def traced(database: str, *, uri: bool = False, timeout: float = 5.0) -> sqlite3.Connection:
            db = connect(database, uri=uri, timeout=timeout)
            db.set_trace_callback(trace)
            return db

        names = ("alpha", "beta", "gamma", "delta")
        with patch("sqlite3.connect", traced):
            first = await self.client.read(*names)
            self.assertEqual([item.status for item in first], ["refreshed"] * 4)
            self.assertEqual(len(commits), 1)
            second = await self.client.read(*names)
            self.assertEqual([item.status for item in second], ["hit"] * 4)
            self.assertEqual(len(commits), 1)
