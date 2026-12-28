import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from skill_lookup.application import Signature, Source
from skill_lookup.application.discovery import CachedSkill
from skill_lookup.domain.documents import Markdown
from skill_lookup.domain.skills import Skill
from skill_lookup.infrastructure.cache import SQLiteCache
from skill_lookup.infrastructure.files import SkillFiles
from skill_lookup.infrastructure.index import SQLitePassageIndex


class StorageTests(TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.database = self.root / "v1.sqlite3"
        self.files = SkillFiles(self.root, home=self.root)

    def test_existing_v1_cache_accepts_only_the_recorded_version(self) -> None:
        path = self.root / "example/SKILL.md"
        legacy = Source(path, Signature("1:2:3:4:5"))
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("CREATE TABLE documents(path TEXT PRIMARY KEY, signature TEXT, body TEXT)")
            db.execute(
                "INSERT INTO documents VALUES (?,?,?)", (str(path), legacy.signature, "body")
            )
            db.execute(
                "CREATE TABLE skill_metadata(path TEXT PRIMARY KEY, signature TEXT, name TEXT, description TEXT)"
            )
            db.execute(
                "INSERT INTO skill_metadata VALUES (?,?,?,?)",
                (str(path), legacy.signature, "name", "about"),
            )
        cache = SQLiteCache(self.database)
        self.assertEqual(cache.get_document(legacy), Markdown("body"))
        self.assertEqual(
            cache.load_metadata([str(path)]),
            {str(path): CachedSkill(legacy.signature, Skill(str(path), "name", "about"))},
        )
        self.assertIsNone(cache.get_document(Source(path, Signature("different"))))

    def test_aliases_validate_configuration_and_refresh_on_the_same_client(self) -> None:
        config = self.files.store.parent / "aliases.json"
        config.parent.mkdir(parents=True)
        for name in ("one", "two"):
            (self.root / f"{name}.md").write_text(name, encoding="utf-8")
            config.write_text('{"bundle":{"paths":["' + name + '.md"]}}', encoding="utf-8")
            self.assertEqual(list(self.files.resolve(["bundle"])), [self.root / f"{name}.md"])
        for invalid in (
            "{",
            "[]",
            '{"bundle": {"paths": []}}',
            '{"bundle": {"paths": "one.md"}}',
            '{"bundle": {"paths": ["one.md"], "optional": [false]}}',
            '{"bundle": {"paths": ["two.md"], "prefer": 1}}',
            '{"bundle": {"paths": ["one.md"], "typo": true}}',
            '{"../other": {"paths": ["two.md"]}}',
        ):
            with self.subTest(invalid=invalid):
                config.write_text(invalid, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "aliases.json"):
                    self.files.resolve(["bundle"])

    def test_metadata_and_indexing_reject_a_changed_version(self) -> None:
        path = self.root / "tool/SKILL.md"
        path.parent.mkdir()
        path.write_text("---\nname: old\n---\n", encoding="utf-8")
        versions = self.files.scan([self.root])
        source = Source(path, versions[str(path)])
        path.write_text("---\nname: changed\n---\n", encoding="utf-8")
        with self.assertRaisesRegex(OSError, "Source changed"):
            self.files.metadata(source)
        with self.assertRaisesRegex(OSError, "Source changed"):
            self.files.read_version(source)

    def test_cache_scopes_large_batches_to_live_paths(self) -> None:
        cache = SQLiteCache(self.database)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute(
                "CREATE TABLE skill_metadata(path TEXT PRIMARY KEY, signature TEXT, name TEXT, description TEXT)"
            )
            db.executemany(
                "INSERT INTO skill_metadata VALUES (?,?,?,?)",
                ((str(i), "v1", "name", "help") for i in range(2000)),
            )
        requested = [str(i) for i in range(1010)]
        self.assertEqual(set(cache.load_metadata(requested)), set(requested))
        self.assertEqual(cache.load_metadata([]), {})

    def test_index_loads_only_changed_sources_and_respects_the_search_scope(self) -> None:
        with closing(sqlite3.connect(":memory:")) as db:
            try:
                db.execute("CREATE VIRTUAL TABLE probe USING fts5(body, tokenize='trigram')")
            except sqlite3.OperationalError as error:
                self.skipTest(str(error))
        first = Source(self.root / "one.md", Signature("one"))
        second = Source(self.root / "two.md", Signature("two"))
        updated = Source(first.path, Signature("three"))
        reads: list[Source] = []

        def load(source: Source) -> Markdown:
            reads.append(source)
            return Markdown(f"# Source\nmarker {source.signature}\n")

        index = SQLitePassageIndex(self.database)
        self.assertEqual(len(index.search([first, second], ("marker",), load)), 2)
        hits = index.search([updated, second], ("marker",), load)
        self.assertEqual({hit.body for hit in hits}, {"marker two", "marker three"})
        self.assertEqual(index.search([second], ("three",), load), [])
        self.assertEqual(reads, [first, second, updated])

    def test_index_propagates_source_errors_without_retrying(self) -> None:
        index = SQLitePassageIndex(self.database)
        source = Source(self.root / "a.md", Signature("v1"))
        count = 0

        def unavailable(item: Source) -> Markdown:
            nonlocal count
            count += 1
            raise OSError("Source changed during indexing. Retry.")

        with self.assertRaisesRegex(OSError, "Source changed"):
            index.search([source], ("test",), unavailable)
        self.assertEqual(count, 1)

    def test_index_reads_before_the_write_transaction(self) -> None:
        index = SQLitePassageIndex(self.database)
        source = Source(self.root / "a.md", Signature("v1"))

        def load(item: Source) -> Markdown:
            with closing(sqlite3.connect(self.database, timeout=0.0)) as writer, writer:
                try:
                    writer.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError as error:
                    self.fail(f"Write lock held during source read: {error}")
            return Markdown("test")

        self.assertEqual(index.search([source], ("test",), load)[0].body, "test")

    def test_index_handles_large_scopes_with_a_low_variable_limit(self) -> None:
        from unittest.mock import patch

        index = SQLitePassageIndex(self.database)
        sources = [Source(self.root / f"item-{i:04}.md", Signature("current")) for i in range(1010)]
        connect = sqlite3.connect

        def limited(
            database: str, *, uri: bool = False, timeout: float = 5.0
        ) -> sqlite3.Connection:
            db = connect(database, uri=uri, timeout=timeout)
            db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999)
            return db

        def load(item: Source) -> Markdown:
            return Markdown("# Title\nmarker")

        with patch("sqlite3.connect", limited):
            for selected in (sources, sources[4:]):
                hits = index.search(selected, ("marker",), load)
                self.assertEqual([hit.path for hit in hits], [item.path for item in selected[:3]])

    def test_store_and_extra_roots_resolve_scan_and_compact(self) -> None:
        primary = self.root / "codex-skills"
        extra = self.root / "extra-skills"
        store = self.root / ".local" / "share" / "skill-lookup" / "skills"
        for folder, label in (
            (primary / "shared-name", "primary"),
            (extra / "shared-name", "extra-shadowed"),
            (extra / "extra-only", "extra"),
            (store / "store-only", "store"),
        ):
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(f"---\nname: {label}\n---\n", encoding="utf-8")

        files = SkillFiles(primary, home=self.root, extra_roots=[extra], store=store)
        self.assertEqual(
            list(files.resolve(["shared-name", "extra-only", "store-only"])),
            [
                (primary / "shared-name" / "SKILL.md").resolve(),
                (extra / "extra-only" / "SKILL.md").resolve(),
                (store / "store-only" / "SKILL.md").resolve(),
            ],
        )
        scanned = files.scan(())
        self.assertIn(str((extra / "extra-only" / "SKILL.md").resolve()), scanned)
        self.assertIn(str((store / "store-only" / "SKILL.md").resolve()), scanned)
        self.assertEqual(
            files.compact_target((extra / "extra-only" / "SKILL.md").resolve()), "extra-only"
        )
        self.assertEqual(
            files.compact_target((store / "store-only" / "SKILL.md").resolve()), "store-only"
        )

    def test_async_lookup_reads_xdg_data_home_and_skill_lookup_dirs(self) -> None:
        import os
        from unittest.mock import patch

        from skill_lookup.api import AsyncSkillLookup

        extra = self.root / "custom-skills"
        xdg_data = self.root / "xdg-data"
        store_skill = xdg_data / "skill-lookup" / "skills" / "archived" / "SKILL.md"
        extra_skill = extra / "plugged" / "SKILL.md"
        for path in (store_skill, extra_skill):
            path.parent.mkdir(parents=True)
            path.write_text("---\nname: test\n---\n", encoding="utf-8")

        env = {
            "XDG_DATA_HOME": str(xdg_data),
            "SKILL_LOOKUP_DIRS": str(extra),
        }
        with patch.dict(os.environ, env, clear=False):
            lookup = AsyncSkillLookup(root=self.root, database=self.database)
            isolated = AsyncSkillLookup(home=self.root)
        self.assertEqual(isolated.files.store, self.root / ".local/share/skill-lookup/skills")
        self.assertEqual(
            list(lookup.files.resolve(["plugged", "archived"])),
            [extra_skill.resolve(), store_skill.resolve()],
        )
