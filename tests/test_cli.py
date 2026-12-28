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

    def test_help_and_reserved_names_keep_the_original_command_forms(self) -> None:
        for verb, flag in (([], "--find"), (["remember"], "--evidence"), (["recall"], "--search")):
            for option in ("-h", "--help"):
                with self.subTest(verb=verb, option=option):
                    output = self.lookup(*verb, option)
                    self.assertIn(flag, output.stdout)
                    self.assertEqual(output.stderr, "")
        self.document(self.skills / "recall/SKILL.md", "literal\n")
        self.assertEqual(self.lookup("--", "recall").stdout, "literal\n")
        self.assertEqual(self.lookup("--status", "recall").stderr, "hit recall\n")

    def test_top_level_help_lists_lookup_options_and_management_commands(self) -> None:
        for option in ("-h", "--help"):
            with self.subTest(option=option):
                output = self.lookup(option)
                self.assertIn("--find", output.stdout)
                self.assertIn("--search", output.stdout)
                self.assertIn("Commands:", output.stdout)
                for command in ("install", "load", "bootstrap", "profile"):
                    self.assertIn(command, output.stdout)
                self.assertEqual(output.returncode, 0)
        self.assertIn("--target", self.lookup("load", "-h").stdout)

    def test_install_includes_are_reused_by_update(self) -> None:
        source = self.home / "bundle"
        self.document(source / "tools/demo/SKILL.md", "---\nname: demo\n---\nExample\n")
        self.document(source / "common/guide.md", "# Guide\n")
        note = self.document(source / "notes.md", "old\n")
        self.lookup(
            "install",
            str(source),
            "--path",
            "tools/demo",
            "--include",
            "common=docs",
            "--include",
            "notes.md=extras/notes.md",
        )
        self.assertEqual(self.lookup("demo/docs/guide.md").stdout, "# Guide\n")
        note.write_text("updated\n", encoding="utf-8")
        self.lookup("update", "demo")
        self.assertEqual(self.lookup("demo/extras/notes.md").stdout, "updated\n")
        self.assertIn("ok", self.lookup("verify", "demo").stdout)

    def test_usage_errors_have_no_data_or_traceback(self) -> None:
        for args in (
            ("--compact", "cc"),
            ("--section", "Title", "--search", "body", "cc"),
            ("remember", "missing-inputs"),
            ("recall",),
            ("recall", "key", "--search", "query"),
            ("recall", "--search", " "),
            ("--find", "word", "--limit", "not-a-number"),
        ):
            with self.subTest(args=args):
                result = self.lookup(*args, check=False)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertTrue(result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_bundle_deduplicates_and_reuses_unchanged_documents(self) -> None:
        self.document(self.skills / "effective-writing/SKILL.md", "writing\n")
        base = self.document(self.skills / "effective-writing/references/base-writing.md", "base\n")
        self.document(self.skills / "ai-slop-thresher/SKILL.md", "한국어\n")
        clang = self.document(self.shared / "clang/SKILL.md", "clang\n")
        self.document(self.shared / "dynamic-linking/SKILL.md", "linker\n")
        arguments = ("--status", "ko-writing", "clang", "dynamic-linking", str(base), str(clang))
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

    def test_missing_required_reference_fails_before_printing(self) -> None:
        self.document(self.skills / "effective-writing/SKILL.md", "writing\n")
        (self.skills / "effective-writing/references").mkdir()
        self.document(self.skills / "ai-slop-thresher/SKILL.md", "한국어\n")
        result = self.lookup("ko-writing", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("base-writing.md", result.stderr)

    def test_ko_writing_includes_installed_humanize_korean_once(self) -> None:
        self.document(self.skills / "effective-writing/SKILL.md", "writing\n")
        self.document(self.skills / "effective-writing/references/base-writing.md", "base\n")
        self.document(self.skills / "ai-slop-thresher/SKILL.md", "thresh\n")
        self.document(self.shared / "humanize-korean/SKILL.md", "# Humanize\nshared\n")
        self.assertEqual(
            self.lookup("ko-writing").stdout, "writing\nbase\nthresh\n# Humanize\nshared\n"
        )
        self.document(self.skills / "humanize-korean/SKILL.md", "# Humanize\nprimary\n")
        self.assertEqual(
            self.lookup("ko-writing", "humanize-korean").stdout,
            "writing\nbase\nthresh\n# Humanize\nprimary\n",
        )
        self.require_trigram()
        self.assertIn("Humanize", self.lookup("--search", "primary", "ko-writing").stdout)

    def test_ko_writing_defers_long_guides_until_explicitly_requested(self) -> None:
        store = self.home / ".local/share/skill-lookup/skills"
        self.document(store / "ko-writing-core/SKILL.md", "# Core\nbrief\n")
        self.document(self.skills / "clang/SKILL.md", "clang\n")
        self.document(self.skills / "effective-writing/SKILL.md", "writing\n")
        self.document(self.skills / "effective-writing/references/base-writing.md", "base\n")
        self.document(self.skills / "ai-slop-thresher/SKILL.md", "thresh\n")
        self.document(self.shared / "humanize-korean/SKILL.md", "rewrite\n")

        result = self.lookup("--status", "ko-writing", "clang", "ko-writing-core")
        self.assertEqual(result.stdout, "# Core\nbrief\nclang\n")
        self.assertEqual(len(result.stderr.splitlines()), 2)
        self.assertEqual(self.lookup("--section", "Core", "ko-writing").stdout, "# Core\nbrief\n")
        self.assertEqual(
            self.lookup("ko-writing-full", "humanize-korean").stdout,
            "writing\nbase\nthresh\nrewrite\n",
        )
        self.require_trigram()
        for term in ("brief", "rewrite", "thresh"):
            self.assertIn(term, self.lookup("--search", term, "ko-writing").stdout)

    def test_ko_writing_core_works_without_full_bundle(self) -> None:
        self.document(self.shared / "ko-writing-core/SKILL.md", "# Core\nbrief\n")
        self.assertEqual(self.lookup("ko-writing").stdout, "# Core\nbrief\n")
        result = self.lookup("ko-writing-full", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stderr)
        self.assertEqual(result.stdout, "")
        self.document(self.skills / "effective-writing/SKILL.md", "writing\n")
        self.document(self.skills / "effective-writing/references/base-writing.md", "base\n")
        self.document(self.skills / "ai-slop-thresher/SKILL.md", "thresh\n")
        self.assertEqual(self.lookup("ko-writing-full").stdout, "writing\nbase\nthresh\n")

    def test_bom_on_first_heading_in_cached_document(self) -> None:
        self.document(self.skills / "notes/SKILL.md", "\ufeff# First\nneedle\n")
        self.lookup("notes")
        result = self.lookup("--section", "First", "notes")
        self.assertEqual(result.stdout, "# First\nneedle\n")

    def test_bom_on_first_heading_in_existing_search_index(self) -> None:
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

    def test_known_section_needs_no_search_index(self) -> None:
        section = "## Compile\ncompiler options\n### Flags\n-g\n"
        self.document(
            self.skills / "clang/SKILL.md", "# Guide\n" + section + "## Link\nlinker flags\n"
        )
        result = self.lookup("--section", "Compile", "clang")
        self.assertEqual(result.stdout, section)
        self.assertNotIn("passages", self.tables())

    def test_find_ranks_exact_names_and_limits_results_without_printing_bodies(self) -> None:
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

    def test_find_matches_all_terms_and_refreshes_only_live_metadata(self) -> None:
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

    def test_find_accepts_explicit_roots_and_falls_back_without_cache(self) -> None:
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
        self.assertEqual(
            result.stdout, f"db\t{main.resolve()}\tDatabase tools for administrators.\n"
        )
        self.assertEqual(self.lookup("--find", "ignored", str(root)).stdout, "")

    def test_find_handles_linked_skills_and_cycles(self) -> None:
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

    def test_find_follows_linked_collections_and_rechecks_retargeted_links(self) -> None:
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

    def test_compact_find_targets_round_trip_with_duplicates_and_reserved_names(self) -> None:
        contents = []
        for folder, label in (
            (self.skills / "demo", "primary"),
            (self.shared / "demo", "shadowed"),
            (self.shared / "vendor/demo", "nested"),
            (self.shared / "ko-writing", "reserved"),
            (self.shared / "ko-writing-full", "reserved full"),
            (self.skills / ".system/tool", "bundled"),
        ):
            body = (
                f"---\nname: {folder.name}\ndescription: Find this {label} example.\n---\n{label}\n"
            )
            self.document(folder / "SKILL.md", body)
            contents.append(body)
        rows = self.lookup(
            "--compact", "--limit", str(len(contents)), "--find", "example"
        ).stdout.splitlines()
        targets = [line.split("\t")[0] for line in rows]
        self.assertIn("demo", targets)
        self.assertIn("vendor/demo", targets)
        self.assertIn(".system/tool", targets)
        self.assertNotIn("ko-writing", targets)
        self.assertNotIn("ko-writing-full", targets)
        self.assertCountEqual([self.lookup(target).stdout for target in targets], contents)

    def test_compact_targets_use_resolved_home_and_skill_roots(self) -> None:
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

    def test_find_ranks_word_matches_before_substrings(self) -> None:
        for title in ("google-ai", "sdk-go", "go-build"):
            self.document(self.skills / title / "SKILL.md", f"---\nname: {title}\n---\n")
        names = [line.split("\t")[0] for line in self.lookup("--find", "go").stdout.splitlines()]
        self.assertEqual(names, ["go-build", "sdk-go", "google-ai"])

    def test_repeated_find_scans_once_and_deduplicates_in_query_order(self) -> None:
        for name in ("a", "a-extra", "beta"):
            self.document(self.skills / name / "SKILL.md", f"---\nname: {name}\n---\n")
        result = self.lookup(
            "--compact",
            "--status",
            "--find",
            "beta",
            "--find",
            "a",
            "--find",
            "BETA",
            "--limit",
            "1",
        )
        self.assertEqual(
            [line.split("\t")[0] for line in result.stdout.splitlines()], ["beta", "a"]
        )
        self.assertEqual(result.stderr, "3 skills, 0 cached\n")
        invalid = self.lookup("--find", "a", "--find", " ", check=False)
        self.assertEqual((invalid.returncode, invalid.stdout), (2, ""))

    def test_find_json_emits_full_descriptions_and_deduplicates_across_queries(self) -> None:
        import json

        alpha = self.document(
            self.skills / "alpha/SKILL.md",
            "---\nname: alpha\ndescription: Alpha tools for linkers\n---\nbody\n",
        )
        self.document(
            self.skills / "beta/SKILL.md",
            "---\nname: beta\ndescription: Beta linker support\n---\n",
        )
        result = self.lookup("--json", "--find", "linker", "--find", "alpha", "--limit", "1")
        payload = json.loads(result.stdout)
        self.assertEqual([entry["query"] for entry in payload], ["linker", "alpha"])
        first = payload[0]["skills"]
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]["name"], "alpha")
        self.assertEqual(first[0]["path"], str(alpha.resolve()))
        self.assertEqual(first[0]["description"], "Alpha tools for linkers")
        self.assertEqual(payload[1]["skills"], [])
        self.assertEqual(
            json.loads(self.lookup("--json", "--find", "missing").stdout),
            [{"query": "missing", "skills": []}],
        )

    def test_search_json_emits_terms_and_passage_bodies(self) -> None:
        import json

        self.require_trigram()
        path = self.document(
            self.skills / "notes/SKILL.md", "# Guide\n## Flags\nRUNPATH controls lookup.\n"
        )
        result = self.lookup("--json", "--search", "RUNPATH", "notes")
        payload = json.loads(result.stdout)
        self.assertEqual(payload["terms"], ["runpath"])
        self.assertEqual(len(payload["passages"]), 1)
        passage = payload["passages"][0]
        self.assertEqual(passage["path"], str(path.resolve()))
        self.assertEqual(passage["heading"], "Flags")
        self.assertIn("RUNPATH controls lookup.", passage["text"])

    def test_json_requires_find_or_search_and_rejects_compact(self) -> None:
        self.document(self.skills / "example/SKILL.md", "# Example\nbody\n")
        for args in (
            ("--json", "example"),
            ("--json", "--compact", "--find", "example"),
            ("--json", "--section", "Example", "example"),
            ("--json", "--toc", "example"),
        ):
            with self.subTest(args=args):
                result = self.lookup(*args, check=False)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertTrue(result.stderr)

    def test_find_keeps_tie_order_and_casefolded_matches_across_cache_states(self) -> None:
        paths = [
            self.document(
                self.skills / f"{folder}/SKILL.md",
                "---\nname: Straße\ndescription: linker support\n---\n",
            )
            for folder in ("one", "two", "three")
        ]
        for hits in (0, 3):
            result = self.lookup("--find", "STRASSE LINKER", "--limit", "2", "--status")
            matches = [line.split("\t")[1] for line in result.stdout.splitlines()]
            self.assertEqual(matches, [str(paths[i].resolve()) for i in (0, 2)])
            self.assertIn(f"3 skills, {hits} cached", result.stderr)

    def test_repeated_roots_and_links_use_one_live_metadata_record(self) -> None:
        external = self.home / "external"
        self.document(external / "tool/SKILL.md", "---\nname: linked-tool\n---\n")
        self.skills.mkdir(parents=True)
        try:
            (self.skills / "alias").symlink_to(external, target_is_directory=True)
        except OSError as error:
            self.skipTest(str(error))
        for hits in (0, 1):
            result = self.lookup("--find", "tool", "--status", str(self.skills), str(external))
            self.assertEqual(len(result.stdout.splitlines()), 1)
            self.assertIn(f"1 skills, {hits} cached", result.stderr)

    def test_find_rejects_blank_queries_and_invalid_limits(self) -> None:
        for args in (
            (),
            ("--find", " "),
            ("--find", "x", "--limit", "0"),
            ("--limit", "2", "example"),
            ("--find", "x", "--section", "Notes"),
        ):
            with self.subTest(args=args):
                self.assertEqual(self.lookup(*args, check=False).returncode, 2)

    def test_find_searches_beyond_the_output_limit_and_bounds_long_descriptions(self) -> None:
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

    def test_find_ignores_unterminated_front_matter(self) -> None:
        self.document(self.skills / "broken/SKILL.md", "---\ndescription: hidden\n# Body\n")
        self.assertEqual(self.lookup("--find", "hidden").stdout, "")
        self.assertTrue(self.lookup("--find", "broken").stdout.startswith("broken\t"))

    def test_version_matches_project_metadata(self) -> None:
        project = Path(__file__).resolve().parents[1] / "pyproject.toml"
        version = next(
            line.split('"')[1]
            for line in project.read_text().splitlines()
            if line.startswith("version = ")
        )
        self.assertEqual(self.lookup("--version").stdout.strip(), f"skill-lookup {version}")

    def require_trigram(self) -> None:
        with closing(sqlite3.connect(":memory:")) as db:
            try:
                db.execute("CREATE VIRTUAL TABLE probe USING fts5(body, tokenize='trigram')")
            except sqlite3.OperationalError as error:
                self.skipTest(f"SQLite FTS5 trigram tokenizer unavailable: {error}")

    def test_searches_reference_and_refreshes_changed_passage(self) -> None:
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

    def test_search_uses_case_insensitive_markdown_files_and_skips_directories(self) -> None:
        self.require_trigram()
        folder = self.skills / "tool"
        upper = self.document(folder / "README.MD", "# Reference\nsearchneedle\n")
        (folder / "empty.md").mkdir()
        self.document(folder / ".git/internal.md", "searchneedle\n")
        result = self.lookup("--search", "searchneedle", "tool", check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"{upper.resolve()} | Reference\nsearchneedle\n")

    def test_compact_search_returns_a_reusable_section_target(self) -> None:
        self.require_trigram()
        text = "## Linker\n" + "prefix " * 60 + "RUNPATH here.\n"
        self.document(self.shared / "elf/references/notes.md", text)
        result = self.lookup("--compact", "--search", "RUNPATH", "elf")
        target, heading, preview = result.stdout.rstrip().split("\t")
        self.assertEqual(target, "elf/references/notes.md")
        self.assertIn("RUNPATH", preview)
        self.assertLessEqual(len(preview), 80)
        self.assertEqual(self.lookup("--section", heading, target).stdout, text)

    def test_read_and_search_fall_back_if_the_cache_cannot_be_created(self) -> None:
        self.require_trigram()
        self.cache.write_text("blocked", encoding="utf-8")
        body = "# Tracing\nInspect debug output.\n"
        source = self.document(self.shared / "debug/SKILL.md", body)
        read = self.lookup("--status", "debug")
        self.assertEqual((read.stdout, read.stderr), (body, "source debug\n"))
        found = self.lookup("--search", "debug", "debug")
        self.assertEqual(found.stdout, f"{source.resolve()} | Tracing\nInspect debug output.\n")
        self.assertEqual(self.cache.read_text(encoding="utf-8"), "blocked")

    def test_fenced_headings_and_nested_sections_have_the_same_boundaries(self) -> None:
        self.require_trigram()
        section = "## Build\n```sh\n# Literal\nuniqueprobe\n```\n### Flags\n-O2\n"
        path = self.document(self.skills / "cc/SKILL.md", "# Guide\n" + section + "## End\n")
        self.assertEqual(self.lookup("--section", "Build", "cc").stdout, section)
        hit = self.lookup("--search", "uniqueprobe", "cc")
        self.assertEqual(hit.stdout, f"{path.resolve()} | Build\n```sh # Literal uniqueprobe ```\n")
        missing = self.lookup("--section", "Literal", "cc", check=False)
        self.assertEqual((missing.returncode, missing.stdout), (1, ""))
        self.assertIn("Heading not found: Literal", missing.stderr)


if __name__ == "__main__":
    unittest.main()
