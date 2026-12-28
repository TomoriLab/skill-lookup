from pathlib import Path

from .base import LookupCLI


class DispatchCLI(LookupCLI):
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

    def test_usage_errors_have_no_data_or_traceback(self) -> None:
        for args in (
            ("--compact", "cc"),
            ("--section", "Title", "--search", "body", "cc"),
            ("remember", "missing-inputs"),
            ("recall",),
            ("recall", "key", "--search", "query"),
            ("recall", "--search", " "),
            ("--find", "word", "--limit", "not-a-number"),
            ("--version", "--limit", "0"),
            ("--version", "--max-tokens", "z"),
        ):
            with self.subTest(args=args):
                result = self.lookup(*args, check=False)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertTrue(result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_version_matches_project_metadata(self) -> None:
        project = Path(__file__).resolve().parents[2] / "pyproject.toml"
        version = next(
            line.split('"')[1]
            for line in project.read_text().splitlines()
            if line.startswith("version = ")
        )
        self.assertEqual(self.lookup("--version").stdout.strip(), f"skill-lookup {version}")
