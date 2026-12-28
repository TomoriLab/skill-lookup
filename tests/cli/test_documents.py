import sqlite3
from contextlib import closing

from .base import LookupCLI


class DocumentsCLI(LookupCLI):
    def test_token_budget_bounds_an_oversized_first_line_without_splitting_hangul(self) -> None:
        original = "x" * 39 + "\u1112\u1161\u11ab" + "y" * 9958 + "\n"
        self.document(self.skills / "long/SKILL.md", original)
        result = self.lookup("--max-tokens", "10", "long")
        self.assertEqual(result.stdout.splitlines()[0], "x" * 39)
        self.assertIn("[truncated at ~10 tokens", result.stdout)
        self.assertEqual(self.lookup("long").stdout, original)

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

    def test_passage_previews_do_not_start_inside_a_combining_sequence(self) -> None:
        self.require_trigram()
        text = "e\u0301" * 35 + "xneedle" + "y" * 180
        self.document(self.skills / "demo/SKILL.md", f"# Guide\n{text}\n")
        plain = self.lookup("--search", "needle", "demo").stdout.splitlines()[1]
        compact = self.lookup("--compact", "--search", "needle", "demo").stdout.split("\t")[2]
        for excerpt in (plain, compact.removeprefix("...")):
            self.assertTrue(excerpt.startswith("e\u0301"))
            self.assertIn("needle", excerpt)

    def test_passage_previews_use_the_search_terms_lowercase_spelling(self) -> None:
        self.require_trigram()
        text = "Straße " + "x" * 185 + " strasse"
        self.document(self.skills / "demo/SKILL.md", f"# Guide\n{text}\n")
        for options in ((), ("--compact",)):
            with self.subTest(options=options):
                result = self.lookup(*options, "--search", "strasse", "demo")
                self.assertIn("strasse", result.stdout)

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
