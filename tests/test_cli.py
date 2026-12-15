import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


class LookupCLI(unittest.TestCase):
    def setUp(self):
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
            "XDG_CACHE_HOME": str(self.cache),
            "PYTHONIOENCODING": "utf-8",
        }
        binary = os.environ.get("SKILL_LOOKUP_BIN")
        self.command = [binary] if binary else [sys.executable, "-m", "skill_lookup"]

    def lookup(self, *arguments, check=True):
        return subprocess.run(
            [*self.command, *arguments],
            cwd=self.home,
            env=self.env,
            capture_output=True,
            encoding="utf-8",
            check=check,
        )

    def document(self, path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return path

    def tables(self):
        database = self.cache / "codex-skill-lookup" / "v1.sqlite3"
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
            return {name for (name,) in db.execute("SELECT name FROM sqlite_master")}

    def test_bundle_deduplicates_and_reuses_unchanged_documents(self):
        self.document(self.skills / "effective-writing/SKILL.md", "writing\n")
        base = self.document(
            self.skills / "effective-writing/references/base-writing.md", "base\n"
        )
        self.document(self.skills / "ai-slop-thresher/SKILL.md", "한국어\n")
        clang = self.document(self.shared / "clang/SKILL.md", "clang\n")
        self.document(self.shared / "dynamic-linking/SKILL.md", "linker\n")
        arguments = (
            "--status", "ko-writing", "clang", "dynamic-linking", str(base), str(clang)
        )
        expected = "writing\nbase\n한국어\nclang\nlinker\n"
        for status in ("refreshed", "hit"):
            with self.subTest(status=status):
                result = self.lookup(*arguments)
                self.assertEqual(result.stdout, expected)
                self.assertEqual(
                    [line.split()[0] for line in result.stderr.splitlines()], [status] * 5
                )

        self.document(clang, "updated clang\n")
        refreshed = self.lookup(*arguments)
        self.assertEqual(refreshed.stdout, expected.replace("clang", "updated clang"))
        self.assertEqual(
            [line.split()[0] for line in refreshed.stderr.splitlines()],
            ["hit", "hit", "hit", "refreshed", "hit"],
        )
        self.assertNotIn("passages", self.tables())

    def test_missing_required_reference_fails_before_printing(self):
        self.document(self.skills / "effective-writing/SKILL.md", "writing\n")
        (self.skills / "effective-writing/references").mkdir()
        self.document(self.skills / "ai-slop-thresher/SKILL.md", "한국어\n")
        result = self.lookup("ko-writing", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("base-writing.md", result.stderr)

    def test_bom_on_first_heading_in_cached_document(self):
        self.document(self.skills / "notes/SKILL.md", "\ufeff# First\nneedle\n")
        self.lookup("notes")
        result = self.lookup("--section", "First", "notes")
        self.assertEqual(result.stdout, "# First\nneedle\n")

    def test_bom_on_first_heading_in_existing_search_index(self):
        self.require_trigram()
        path = self.document(self.skills / "notes/SKILL.md", "\ufeff# First\nneedle\n")
        self.lookup("--search", "needle", "notes")
        database = self.cache / "codex-skill-lookup/v1.sqlite3"
        with closing(sqlite3.connect(database)) as db:
            # Restore the unversioned signature and passage created by the old parser.
            db.execute("UPDATE search_sources SET signature=replace(signature,'bom1:', '')")
            db.execute("UPDATE passages SET heading='(preamble)'")
            db.commit()
        result = self.lookup("--search", "needle", "notes")
        self.assertEqual(result.stdout, f"{path.resolve()} | First\nneedle\n")

    def test_known_section_needs_no_search_index(self):
        section = "## Compile\ncompiler options\n### Flags\n-g\n"
        self.document(
            self.skills / "clang/SKILL.md", "# Guide\n" + section + "## Link\nlinker flags\n"
        )
        result = self.lookup("--section", "Compile", "clang")
        self.assertEqual(result.stdout, section)
        self.assertNotIn("passages", self.tables())

    def test_find_ranks_exact_names_and_limits_results_without_printing_bodies(self):
        for index in range(8):
            self.document(
                self.shared / f"other-{index}/SKILL.md",
                f"---\nname: other-{index}\ndescription: Supports Zig\n---\n",
            )
        exact = self.document(
            self.skills / "vendor/compiler/SKILL.md",
            "\ufeff---\nname: 'zig'\ndescription: >-\n  Zig tests\n  and builds.\n---\nsecret-body\n",
        )
        self.document(self.shared / "zig-tools/SKILL.md", "# Notes\nsecret-body\n")
        found = self.lookup("--find", "ZIG").stdout.splitlines()
        self.assertEqual(len(found), 5)
        self.assertEqual(found[0], f"zig\t{exact.resolve()}\tZig tests and builds.")
        self.assertTrue(found[1].startswith("zig-tools\t"))
        self.assertEqual(self.lookup("--find", "zig", "--limit", "1").stdout, found[0] + "\n")
        self.assertEqual(self.lookup("--find", "secret-body").stdout, "")
        self.assertNotIn("documents", self.tables())
        self.assertNotIn("passages", self.tables())
        self.assertIn("secret-body", self.lookup(found[0].split("\t")[1]).stdout)

    def test_find_matches_all_terms_and_refreshes_only_live_metadata(self):
        skill = self.skills / "example/SKILL.md"
        self.document(skill, '---\nname: "example"\ndescription: |\n  한글\n  문서 찾기\n---\n')
        for hits in (0, 1):
            result = self.lookup("--status", "--find", "EXAMPLE 한글 찾기")
            self.assertIn("한글 문서 찾기", result.stdout)
            self.assertIn(f"{hits} cached", result.stderr)
        self.document(skill, "---\nname: example\ndescription: An updated summary.\n---\n")
        self.assertEqual(self.lookup("--find", "example 한글").stdout, "")
        self.assertIn("updated", self.lookup("--find", "summary").stdout)
        skill.unlink()
        self.assertEqual(self.lookup("--find", "summary").stdout, "")

    def test_find_accepts_explicit_roots_and_falls_back_without_cache(self):
        self.cache.write_text("unavailable", encoding="utf-8")
        self.document(self.shared / "other/SKILL.md", "---\ndescription: database\n---\n")
        root = self.home / "plugin skills"
        main = self.document(
            root / "db/SKILL.md",
            "---\nname: db\ndescription: Database tools\n  for administrators.\n"
            "metadata:\n  name: ignored\n---\n",
        )
        self.document(root / "db/README.md", "database\n")
        result = self.lookup("--find", "database", str(root), str(root / "db"))
        self.assertEqual(result.stdout, f"db\t{main.resolve()}\tDatabase tools for administrators.\n")
        self.assertEqual(self.lookup("--find", "ignored", str(root)).stdout, "")

    def test_find_handles_linked_skills_and_cycles(self):
        real = self.document(self.home / "linked/SKILL.md", "---\nname: linked\n---\n")
        self.skills.mkdir(parents=True)
        try:
            (self.skills / "alias").symlink_to(real.parent, target_is_directory=True)
            (real.parent / "loop").symlink_to(self.skills, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"Directory symlinks unavailable: {error}")
        found = self.lookup("--find", "linked").stdout.splitlines()
        self.assertEqual(len(found), 1)
        self.assertIn(str(real.resolve()), found[0])

    def test_find_follows_linked_collections_and_rechecks_retargeted_links(self):
        first = self.home / "collection"
        second = self.home / "replacement"
        self.document(first / "nested/SKILL.md", "---\ndescription: first-version\n---\n")
        self.document(second / "nested/SKILL.md", "---\ndescription: second-version\n---\n")
        self.skills.mkdir(parents=True)
        link = self.skills / "group"
        try:
            link.symlink_to(first, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"Directory symlinks unavailable: {error}")
        self.assertIn("nested", self.lookup("--find", "first-version").stdout)
        link.unlink()
        link.symlink_to(second, target_is_directory=True)
        self.assertEqual(self.lookup("--find", "first-version").stdout, "")
        self.assertIn("nested", self.lookup("--find", "second-version").stdout)

    def test_compact_find_targets_round_trip_with_duplicates_and_reserved_names(self):
        contents = []
        for folder, label in (
            (self.skills / "demo", "primary"),
            (self.shared / "demo", "shadowed"),
            (self.shared / "vendor/demo", "nested"),
            (self.shared / "ko-writing", "reserved"),
            (self.skills / ".system/tool", "bundled"),
        ):
            body = f"---\nname: {folder.name}\ndescription: Find this {label} example.\n---\n{label}\n"
            self.document(folder / "SKILL.md", body)
            contents.append(body)
        rows = self.lookup("--compact", "--find", "example").stdout.splitlines()
        targets = [line.split("\t")[0] for line in rows]
        self.assertIn("demo", targets)
        self.assertIn("vendor/demo", targets)
        self.assertIn(".system/tool", targets)
        self.assertNotIn("ko-writing", targets)
        self.assertCountEqual([self.lookup(target).stdout for target in targets], contents)

    def test_compact_targets_use_resolved_home_and_skill_roots(self):
        self.document(self.skills / "vendor/tool/SKILL.md", "---\ndescription: example\n---\n")
        self.document(self.shared / "vendor/other/SKILL.md", "---\ndescription: example\n---\n")
        self.document(self.shared / "vendor/other/notes.md", "## Notes\nexample\n")
        # Exercise noncanonical base paths even when Windows short names are unavailable.
        for key in ("HOME", "USERPROFILE", "CODEX_HOME"):
            base = Path(self.env[key])
            self.env[key] = str(base / ".." / base.name)
        with self.subTest(mode="find"):
            rows = self.lookup("--compact", "--find", "example").stdout.splitlines()
            targets = [line.split("\t")[0] for line in rows]
            self.assertEqual(targets, ["vendor/other", "vendor/tool"])
        with self.subTest(mode="search"):
            self.require_trigram()
            result = self.lookup("--compact", "--search", "example", "vendor/other/notes.md")
            self.assertEqual(result.stdout.split("\t")[0], "vendor/other/notes.md")

    def test_find_ranks_word_matches_before_substrings(self):
        for title in ("google-ai", "sdk-go", "go-build"):
            self.document(self.skills / title / "SKILL.md", f"---\nname: {title}\n---\n")
        names = [line.split("\t")[0] for line in self.lookup("--find", "go").stdout.splitlines()]
        self.assertEqual(names, ["go-build", "sdk-go", "google-ai"])

    def test_find_rejects_blank_queries_and_invalid_limits(self):
        for args in ((), ("--find", " "), ("--find", "x", "--limit", "0"),
                     ("--limit", "2", "example"), ("--find", "x", "--section", "Notes")):
            with self.subTest(args=args):
                self.assertEqual(self.lookup(*args, check=False).returncode, 2)

    def test_find_searches_beyond_the_output_limit_and_bounds_long_descriptions(self):
        for index in range(12):
            self.document(self.skills / f"z{index}/SKILL.md", "# Without metadata\n")
        self.document(
            self.shared / "zz-last/SKILL.md",
            "---\nname: zz-last\ndescription: " + "word " * 80 + "needle\n---\n",
        )
        line = self.lookup("--limit", "1", "--find", "needle").stdout.rstrip()
        name, _, summary = line.split("\t")
        self.assertEqual(name, "zz-last")
        self.assertLessEqual(len(summary), 160)
        self.assertIn("needle", summary)
        compact = self.lookup("--compact", "--find", "needle").stdout.rstrip()
        target, preview = compact.split("\t")
        self.assertEqual(target, "zz-last")
        self.assertIn("needle", preview)
        self.assertLessEqual(len(preview), 80)

    def test_find_ignores_unterminated_front_matter(self):
        self.document(self.skills / "broken/SKILL.md", "---\ndescription: hidden\n# Body\n")
        self.assertEqual(self.lookup("--find", "hidden").stdout, "")
        self.assertTrue(self.lookup("--find", "broken").stdout.startswith("broken\t"))

    def test_version_matches_project_metadata(self):
        project = Path(__file__).resolve().parents[1] / "pyproject.toml"
        version = next(line.split('"')[1] for line in project.read_text().splitlines()
                       if line.startswith("version = "))
        self.assertEqual(self.lookup("--version").stdout.strip(), f"skill-lookup {version}")

    def require_trigram(self):
        with closing(sqlite3.connect(":memory:")) as db:
            try:
                db.execute("CREATE VIRTUAL TABLE probe USING fts5(body, tokenize='trigram')")
            except sqlite3.OperationalError as error:
                self.skipTest(f"SQLite FTS5 trigram tokenizer unavailable: {error}")

    def test_searches_reference_and_refreshes_changed_passage(self):
        self.require_trigram()
        self.document(self.skills / "clang/SKILL.md", "# Overview\nSee references.\n")
        reference = self.document(
            self.skills / "clang/references/flags.md", "## Flags\nUse firstmarker here.\n"
        )
        result = self.lookup("--search", "firstmarker", "clang")
        self.assertEqual(result.stdout, f"{reference.resolve()} | Flags\nUse firstmarker here.\n")
        self.assertIn("passages", self.tables())

        self.document(reference, "## New flags\nUse replacementmarker here.\n")
        self.assertEqual(self.lookup("--search", "firstmarker", "clang").stdout, "")
        updated = self.lookup("--search", "replacementmarker", "clang")
        self.assertEqual(
            updated.stdout, f"{reference.resolve()} | New flags\nUse replacementmarker here.\n"
        )

    def test_compact_search_returns_a_reusable_section_target(self):
        self.require_trigram()
        text = "## Linker\n" + "prefix " * 60 + "RUNPATH here.\n"
        self.document(self.shared / "elf/references/notes.md", text)
        result = self.lookup("--compact", "--search", "RUNPATH", "elf")
        target, heading, preview = result.stdout.rstrip().split("\t")
        self.assertEqual(target, "elf/references/notes.md")
        self.assertIn("RUNPATH", preview)
        self.assertLessEqual(len(preview), 80)
        self.assertEqual(self.lookup("--section", heading, target).stdout, text)


if __name__ == "__main__":
    unittest.main()
