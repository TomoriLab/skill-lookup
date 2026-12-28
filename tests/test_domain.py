from pathlib import Path
from unittest import TestCase

from skill_lookup.domain.documents import Markdown
from skill_lookup.domain.lockfile import LockedSkill, hash_skill_tree
from skill_lookup.domain.memory import Dependencies
from skill_lookup.domain.skills import Skill, SkillQuery


class SkillRules(TestCase):
    def test_front_matter_does_not_advance_into_the_body(self) -> None:
        lines = iter(
            [
                "\ufeff---\n",
                "name: 'cpp'\n",
                "description: >-\n",
                "  compiler\n",
                "  tools\n",
                "---\n",
                "private body\n",
            ]
        )
        skill = Skill.from_lines(Path("cc/SKILL.md"), lines)
        self.assertEqual((skill.name, skill.description), ("cpp", "compiler tools"))
        self.assertEqual(next(lines), "private body\n")

    def test_a_missing_delimiter_discards_untrusted_metadata(self) -> None:
        path = Path("fallback/SKILL.md")
        for lines in ([], ["# Title"], ["---", "name: broken", "description: leaked"]):
            with self.subTest(lines=lines):
                self.assertEqual(Skill.from_lines(path, lines), Skill(str(path), "fallback"))

    def test_all_terms_are_required_before_ranking_and_limiting(self) -> None:
        skills = [
            Skill("a", "llvm", "linker tools"),
            Skill("b", "llvm-linker"),
            Skill("c", "llvm-only"),
            Skill("d", "LLVm Linker"),
        ]
        query = SkillQuery("  LLVM   Linker ")
        self.assertEqual(query.select(skills), [skills[3], skills[1], skills[0]])
        self.assertEqual(query.select(reversed(skills), limit=1), [skills[3]])

    def test_rejects_invalid_queries_even_without_the_cli(self) -> None:
        with self.assertRaises(ValueError):
            SkillQuery("  ")
        with self.assertRaises(ValueError):
            SkillQuery("valid").select([], limit=0)


class DocumentRules(TestCase):
    def test_budget_prefers_whole_lines_and_preserves_untruncated_text(self) -> None:
        text = "abc\r\ndefghij\r\n"
        self.assertEqual(Markdown.truncate_budget(text, 2).splitlines()[0:2], ["abc", ""])
        self.assertEqual(Markdown.truncate_budget(text, 4), text)

    def test_sections_include_subsections_but_search_splits_them(self) -> None:
        text = "\ufeff# Main\nintro\n## Part\n~~~sh\n# Fake\n~~~\n# Next\ntail\n"
        document = Markdown(text)
        self.assertEqual(document.section("Main"), "# Main\nintro\n## Part\n~~~sh\n# Fake\n~~~\n")
        self.assertEqual(
            list(document.passages()),
            [("Main", "intro"), ("Part", "~~~sh\n# Fake\n~~~"), ("Next", "tail")],
        )
        with self.assertRaisesRegex(ValueError, "Heading not found: Fake"):
            document.section("Fake")

    def test_the_preamble_is_searchable_without_changing_raw_text(self) -> None:
        text = "\ufeffintro\r\n# Title\r\nbody\r\n"
        document = Markdown(text)
        self.assertEqual(document.text, text)
        self.assertEqual(list(document.passages()), [("(preamble)", "intro"), ("Title", "body")])
        self.assertEqual(document.section("Title"), "# Title\r\nbody\r\n")


class LockfileRules(TestCase):
    def test_tree_hash_covers_empty_small_and_multi_block_files(self) -> None:
        import hashlib
        from tempfile import TemporaryDirectory

        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "nested").mkdir()
        expected = {}
        for length in (0, 1, 65535, 65536, 65537, 524289):
            name = f"nested/{length}.bin"
            data = bytes(length)
            (root / name).write_bytes(data)
            expected[name] = hashlib.sha256(data).hexdigest()
        manifest = "".join(f"{key}:{value}\n" for key, value in sorted(expected.items()))
        tree, files = hash_skill_tree(root)
        self.assertEqual(files, expected)
        self.assertEqual(tree, hashlib.sha256(manifest.encode()).hexdigest())

    def test_locked_skill_snapshots_the_supplied_file_mapping(self) -> None:
        files = {"SKILL.md": "original"}
        entry = LockedSkill("demo", "local", ".", "local", "local", False, "tree", files, "", "")
        files.clear()
        self.assertEqual(entry.files, {"SKILL.md": "original"})
        self.assertIsInstance(entry.files, frozendict)
        self.assertEqual(hash(entry), hash(LockedSkill.from_dict(entry.to_dict())))


class DependencyRules(TestCase):
    def test_canonical_inputs_and_exact_context_are_independent_of_the_host(self) -> None:
        saved = Dependencies.collect(["src/a", "b", "b"], ["elf", "elf"], ["debug", "v1"])
        self.assertEqual(saved.files, ("b", "src/a"))
        self.assertEqual(saved.skills, ("elf",))
        self.assertTrue(saved.matches(Dependencies.collect(context=["v1", "debug"])))
        self.assertFalse(saved.matches(Dependencies.collect(context=["debug"])))
        self.assertFalse(
            saved.matches(Dependencies.collect(skills=["elf", "cc"], context=saved.context))
        )
        requested = Dependencies.collect([r"src\a", "b"], context=saved.context)
        self.assertTrue(saved.matches(requested, separator="\\"))
        self.assertFalse(saved.matches(requested, separator="/"))
