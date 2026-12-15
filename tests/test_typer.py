"""Check the Typer entry points without launching a shell."""

from unittest import TestCase
from unittest.mock import patch

from typer.testing import CliRunner

from skill_lookup.api import AsyncSkillLookup
from skill_lookup.application.discovery import DiscoveryReport
from skill_lookup.application.documents import SearchResult
from skill_lookup.cli import app, memory_app


class TyperCommands(TestCase):
    def test_version_is_available_without_a_document(self) -> None:
        result = CliRunner().invoke(app, ["--version"])
        self.assertEqual(result.exit_code, 0)
        self.assertTrue(result.stdout.startswith("skill-lookup "))

    def test_memory_help_lists_both_commands(self) -> None:
        help_result = CliRunner().invoke(memory_app, ["--help"])
        self.assertEqual(help_result.exit_code, 0)
        for verb in ("remember", "recall"):
            self.assertIn(verb, help_result.stdout)

    def test_all_commands_use_the_async_client_without_a_flag(self) -> None:
        commands = [
            (app, ["alpha"], "read", []),
            (app, ["--find", "alpha"], "find_many", [DiscoveryReport([], 0, 0)]),
            (app, ["--search", "word", "alpha"], "search", SearchResult(("word",), [])),
            (
                memory_app,
                [
                    "remember",
                    "k",
                    "--result",
                    "r",
                    "--evidence",
                    "e",
                    "--file",
                    "x",
                    "--skill",
                    "alpha",
                ],
                "remember",
                None,
            ),
            (memory_app, ["recall", "k"], "recall", None),
            (memory_app, ["recall", "--search", "word"], "search_memories", []),
        ]
        for command, args, method, response in commands:
            with (
                self.subTest(method=method),
                patch.object(AsyncSkillLookup, method, return_value=response) as call,
            ):
                result = CliRunner().invoke(command, args)
                call.assert_awaited_once()
                self.assertEqual(result.exit_code, 1 if args[0] == "recall" else 0)
