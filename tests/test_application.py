"""Use cases run with in-memory substitutes and no project configuration."""

from collections.abc import Collection, Generator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from threading import Event, get_ident
from unittest import TestCase
from unittest.mock import patch

from skill_lookup.application import Signature, Source
from skill_lookup.application.discovery import CachedSkill, Discovery
from skill_lookup.application.documents import DocumentHandle, DocumentReader
from skill_lookup.application.management import SkillActivity
from skill_lookup.application.management.batch import map_skills
from skill_lookup.application.memory import ResultMemory
from skill_lookup.domain.documents import Markdown
from skill_lookup.domain.memory import Dependencies, Fingerprint, Memory
from skill_lookup.domain.skills import Skill, SkillQuery


class BatchTests(TestCase):
    def test_count_only_batches_skip_name_resolution_and_preserve_input_order(self) -> None:
        def unexpected_name(item: int) -> str:
            self.fail("Progress counts do not need a skill label")

        counts = []
        items = list(range(100))
        result = map_skills(
            str, items, name=unexpected_name, progress=lambda done, total: counts.append(done)
        )
        self.assertEqual(counts, list(range(len(items) + 1)))
        self.assertEqual(result, list(map(str, items)))

    def test_parallel_errors_still_follow_input_order(self) -> None:
        def check(number: int) -> int:
            if number in {20, 24}:
                raise ValueError(f"invalid {number}")
            return number

        with self.assertRaisesRegex(ValueError, "invalid 20"):
            map_skills(check, range(40), activity=lambda item: None)

    def test_activity_follows_running_workers_without_reordering_results(self) -> None:
        caller = get_ident()
        release = {"slow": Event(), "fast": Event()}
        counts: list[int] = []
        activities: list[SkillActivity] = []

        def work(name: str) -> str:
            self.assertTrue(release[name].wait(5))
            return name

        def describe(item: SkillActivity) -> None:
            self.assertEqual(get_ident(), caller)
            activities.append(item)
            if item.others:
                release["fast"].set()
            elif counts[-1] == 1:
                release["slow"].set()

        with patch("os.cpu_count", return_value=2):
            results = map_skills(
                work,
                ["slow", "fast"],
                name=str,
                progress=lambda done, total: counts.append(done),
                activity=describe,
            )
        self.assertEqual(results, ["slow", "fast"])
        self.assertEqual(counts, [0, 1, 2])
        self.assertEqual(activities[1].others, 1)
        self.assertEqual(activities[-1], SkillActivity("slow"))


class FakeCatalog:
    def __init__(self) -> None:
        self.live: list[Source] = []
        self.reads: list[Source] = []
        self.stored: dict[Source, Skill] = {}
        self.writes: list[Source] = []

    def scan(self, roots: Sequence[Path]) -> dict[str, Signature]:
        return {str(s.path): s.signature for s in self.live}

    def metadata(self, source: Source) -> Skill:
        self.reads.append(source)
        if source.path.name == "removed":
            raise FileNotFoundError(source.path)
        return Skill(str(source.path), source.path.name, "tool")

    def load_metadata(self, paths: Collection[str]) -> dict[str, CachedSkill]:
        return {
            str(s.path): CachedSkill(s.signature, skill)
            for s, skill in self.stored.items()
            if str(s.path) in paths
        }

    def save_metadata(self, changed: Mapping[Source, Skill]) -> None:
        self.writes.extend(changed)
        self.stored.update(changed)


class DiscoveryTests(TestCase):
    def test_only_live_versions_participate_and_only_misses_are_read(self) -> None:
        catalog = FakeCatalog()
        old = Source(Path("old"), Signature("one"))
        removed = Source(Path("removed"), Signature("one"))
        hit = Source(Path("hit"), Signature("one"))
        updated = Source(Path("other"), Signature("two"))
        for source in (old, hit, Source(updated.path, Signature("one"))):
            catalog.stored[source] = Skill(
                str(source.path), "old" if source != hit else "hit", "tool"
            )
        catalog.live = [hit, updated, removed]
        report = Discovery(catalog, catalog).find(SkillQuery("tool"))
        self.assertEqual([skill.name for skill in report.skills], ["hit", "other"])
        self.assertEqual((report.scanned, report.cached), (2, 1))
        self.assertEqual(catalog.reads, [updated, removed])
        self.assertEqual(catalog.writes, [updated])


class FakeMemoryStore:
    def __init__(self) -> None:
        self.rows: dict[str, Memory] = {}
        self.closed = False

    def save(self, memory: Memory) -> None:
        self.rows[memory.key] = memory

    def candidates(self, text: str, *, search: bool) -> Generator[Memory]:
        try:
            for row in self.rows.values():
                if search or row.key == text:
                    yield row
        finally:
            self.closed = True


class FakeInputs:
    def __init__(self) -> None:
        self.current = Fingerprint("current")
        self.checks = 0
        self.missing = False

    def fingerprint(self, dependencies: Dependencies) -> Fingerprint:
        self.checks += 1
        if self.missing:
            raise FileNotFoundError
        return self.current


class ResultMemoryTests(TestCase):
    def setUp(self) -> None:
        self.store = FakeMemoryStore()
        self.inputs = FakeInputs()
        self.service = ResultMemory(self.store, self.inputs)
        self.dependencies = Dependencies.collect(["file"], ["skill"])

    def test_filters_precede_digest_work_and_missing_dependencies_are_misses(self) -> None:
        self.service.remember("key", self.dependencies, "result", "evidence")
        wrong = Dependencies.collect(context=["different"])
        self.assertIsNone(self.service.recall("key", wrong))
        self.assertEqual(self.inputs.checks, 1)
        self.inputs.missing = True
        self.assertIsNone(self.service.recall("key", self.dependencies))
        with self.assertRaises(FileNotFoundError):
            self.service.remember("key", self.dependencies, "changed", "new evidence")
        self.assertEqual(self.store.rows["key"].result, "result")

    def test_search_limits_current_keys_after_skipping_stale_inputs(self) -> None:
        self.service.remember("stale", self.dependencies, "same", "proof")
        self.inputs.current = Fingerprint("new")
        for key in ("one", "two", "three", "four"):
            self.service.remember(key, self.dependencies, "same", "proof")
        hits = self.service.search("same", Dependencies.collect())
        self.assertEqual(hits, ["one", "two", "three"])
        self.assertTrue(self.store.closed)
        self.assertEqual(self.inputs.checks, 9)


class FakeDocuments:
    def __init__(self) -> None:
        self.source = Source(Path("notes.md"), Signature("v1"))
        self.reads = 0
        self.saved: dict[Source, Markdown] = {}

    @contextmanager
    def open_document(self, path: Path) -> Generator[DocumentHandle]:
        yield self

    def read(self) -> Markdown:
        self.reads += 1
        return Markdown("# First\ntext\n# Second\nother\n")

    def get_document(self, source: Source) -> Markdown | None:
        return self.saved.get(source)

    def save_documents(self, documents: Mapping[Source, Markdown]) -> bool:
        self.saved.update(documents)
        return True


class DocumentTests(TestCase):
    def test_sections_cache_the_whole_document_and_refresh_on_a_new_version(self) -> None:
        files = FakeDocuments()
        reader = DocumentReader(files, files)
        (first,) = reader.finish([reader.load(files.source.path, "notes")], "First")
        self.assertEqual((first.status, first.text), ("refreshed", "# First\ntext\n"))
        (second,) = reader.finish([reader.load(files.source.path, "notes")], "Second")
        self.assertEqual((second.status, second.text), ("hit", "# Second\nother\n"))
        self.assertEqual(files.reads, 1)
        files.source = Source(files.source.path, Signature("v2"))
        (refreshed,) = reader.finish([reader.load(files.source.path, "notes")])
        self.assertEqual((refreshed.status, files.reads), ("refreshed", 2))
