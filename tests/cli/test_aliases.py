from pathlib import Path

from .base import LookupCLI


class AliasesCLI(LookupCLI):
    def configure_toolkit(self) -> None:
        import json

        bundle = {
            "paths": ["guide/SKILL.md", "guide/references/base.md", "tips/SKILL.md"],
            "optional": ["extra/SKILL.md"],
        }
        aliases = {"toolkit": {**bundle, "prefer": "summary/SKILL.md"}, "toolkit-full": bundle}
        self.document(self.home / ".local/share/skill-lookup/aliases.json", json.dumps(aliases))

    def create_guides(self) -> Path:
        self.document(self.skills / "guide/SKILL.md", "guide\n")
        self.document(self.skills / "tips/SKILL.md", "한국어 tips\n")
        return self.document(self.skills / "guide/references/base.md", "base\n")

    def test_unconfigured_name_reads_the_skill_and_round_trips_in_compact_mode(self) -> None:
        self.document(self.shared / "toolkit/SKILL.md", "direct\n")
        self.assertEqual(self.lookup("toolkit").stdout, "direct\n")
        target = self.lookup("--compact", "--find", "toolkit").stdout.split("\t")[0]
        self.assertEqual(target, "toolkit")
        self.assertEqual(self.lookup(target).stdout, "direct\n")

    def test_bundle_deduplicates_and_reuses_unchanged_documents(self) -> None:
        self.configure_toolkit()
        base = self.create_guides()
        first = self.document(self.shared / "first/SKILL.md", "first\n")
        self.document(self.shared / "second/SKILL.md", "second\n")
        arguments = ("--status", "toolkit", "first", "second", str(base), str(first))
        expected = "guide\nbase\n한국어 tips\nfirst\nsecond\n"
        for status in ("refreshed", "hit"):
            with self.subTest(status=status):
                result = self.lookup(*arguments)
                self.assertEqual(result.stdout, expected)
                self.assertEqual(
                    [line.split()[0] for line in result.stderr.splitlines()], [status] * 5
                )

        self.document(first, "updated first\n")
        refreshed = self.lookup(*arguments)
        self.assertEqual(refreshed.stdout, expected.replace("first", "updated first"))
        self.assertEqual(
            [line.split()[0] for line in refreshed.stderr.splitlines()],
            ["hit", "hit", "hit", "refreshed", "hit"],
        )
        self.assertNotIn("passages", self.tables())

    def test_missing_required_reference_fails_before_printing(self) -> None:
        self.configure_toolkit()
        self.document(self.skills / "guide/SKILL.md", "guide\n")
        (self.skills / "guide/references").mkdir()
        self.document(self.skills / "tips/SKILL.md", "tips\n")
        result = self.lookup("toolkit", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("base.md", result.stderr)

    def test_alias_includes_installed_optional_document_once(self) -> None:
        self.configure_toolkit()
        self.create_guides()
        self.document(self.shared / "extra/SKILL.md", "# Extra\nshared\n")
        self.assertEqual(
            self.lookup("toolkit").stdout, "guide\nbase\n한국어 tips\n# Extra\nshared\n"
        )
        self.document(self.skills / "extra/SKILL.md", "# Extra\nprimary\n")
        self.assertEqual(
            self.lookup("toolkit", "extra").stdout, "guide\nbase\n한국어 tips\n# Extra\nprimary\n"
        )
        self.require_trigram()
        self.assertIn("Extra", self.lookup("--search", "primary", "toolkit").stdout)

    def test_alias_prefers_summary_for_reads_and_searches_all_available_guides(self) -> None:
        self.configure_toolkit()
        store = self.home / ".local/share/skill-lookup/skills"
        self.document(store / "summary/SKILL.md", "# Overview\nbrief\n")
        self.document(self.skills / "first/SKILL.md", "first\n")
        self.create_guides()
        self.document(self.shared / "extra/SKILL.md", "appendix\n")

        result = self.lookup("--status", "toolkit", "first", "summary")
        self.assertEqual(result.stdout, "# Overview\nbrief\nfirst\n")
        self.assertEqual(len(result.stderr.splitlines()), 2)
        self.assertEqual(
            self.lookup("--section", "Overview", "toolkit").stdout, "# Overview\nbrief\n"
        )
        self.assertEqual(
            self.lookup("toolkit-full", "extra").stdout, "guide\nbase\n한국어 tips\nappendix\n"
        )
        self.require_trigram()
        for term in ("brief", "appendix", "tips", "base"):
            self.assertIn(term, self.lookup("--search", term, "toolkit").stdout)

    def test_alias_preferred_document_works_without_full_bundle(self) -> None:
        self.configure_toolkit()
        self.document(self.shared / "summary/SKILL.md", "# Overview\nbrief\n")
        self.assertEqual(self.lookup("toolkit").stdout, "# Overview\nbrief\n")
        result = self.lookup("toolkit-full", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stderr)
        self.assertEqual(result.stdout, "")
        self.create_guides()
        self.assertEqual(self.lookup("toolkit-full").stdout, "guide\nbase\n한국어 tips\n")

    def test_compact_find_targets_round_trip_with_duplicates_and_reserved_names(self) -> None:
        self.configure_toolkit()
        contents = []
        for folder, label in (
            (self.skills / "demo", "primary"),
            (self.shared / "demo", "shadowed"),
            (self.shared / "vendor/demo", "nested"),
            (self.shared / "toolkit", "reserved"),
            (self.shared / "toolkit-full", "reserved full"),
            (self.skills / "update", "command"),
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
        self.assertNotIn("toolkit", targets)
        self.assertNotIn("toolkit-full", targets)
        self.assertNotIn("update", targets)
        self.assertCountEqual([self.lookup(target).stdout for target in targets], contents)
