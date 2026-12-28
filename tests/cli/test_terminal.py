"""Exercise interactive output without depending on the test runner's terminal."""

import json
import os
import re
import sys
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from skill_lookup.application.management import SkillActivity
from skill_lookup.cli import main
from skill_lookup.presentation.progress import track_batch


class Terminal(StringIO):
    def isatty(self) -> bool:
        return True


class TerminalOutput(TestCase):
    description = "Read [red]literal[/red] text."
    document = f"---\nname: sample\ndescription: {description}\n---\n# Notes\n[bold]raw[/bold]\n"

    def setUp(self) -> None:
        home = Path(self.enterContext(TemporaryDirectory()))
        env = {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "CODEX_HOME": str(home / "codex"),
            "XDG_DATA_HOME": str(home / "data"),
            "XDG_CACHE_HOME": str(home / "cache"),
            "SKILL_LOOKUP_DIRS": "",
            "TERM": "xterm-256color",
            "COLUMNS": "90",
        }
        self.enterContext(patch.dict(os.environ, env, clear=True))
        skill = home / "codex/skills/demo/SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text(self.document, encoding="utf-8", newline="\n")

    def render(self, *args: str, styled: bool = False) -> str:
        out, err = Terminal(), Terminal()
        with patch.object(sys, "stdout", out), patch.object(sys, "stderr", err):
            self.assertEqual(main(args), 0, err.getvalue())
        output = out.getvalue()
        if not styled:
            self.assertNotIn("\x1b", output)
        elif os.name != "nt":
            self.assertIn("\x1b[", output)
        return re.sub(r"\x1b\[[0-9;]*m", "", output)

    def test_help_lists_lookup_management_and_memory_commands(self) -> None:
        help_text = self.render("-h", styled=True)
        for label in ("--find", "verify", "remember", "recall"):
            self.assertIn(label, help_text)

    def test_progress_shows_safe_names_before_work_and_preserves_narrow_counts(self) -> None:
        err = Terminal()
        with (
            patch.dict(os.environ, {"COLUMNS": "38", "NO_COLOR": "1"}),
            patch.object(sys, "stderr", err),
            track_batch("Updating", True) as (report, describe),
        ):
            assert report is not None and describe is not None
            report(0, 2)
            describe(SkillActivity("first", 1, fetching=True))
            self.assertIn("Fetching  first +1", err.getvalue())
            describe(SkillActivity("a\x1b\n" + "가" * 20 + "-end"))
            line = err.getvalue().splitlines()[-1]
            self.assertNotIn("\x1b", line)
            self.assertIn("Updating  a", line)
            self.assertIn("...", line)
            self.assertIn("-end", line)
            self.assertIn("0/2", line)
            report(2, 2)
        self.assertIn("2/2", err.getvalue())

    def test_fast_batches_coalesce_redraws_and_keep_phase_and_final_count(self) -> None:
        err = Terminal()
        with (
            patch.dict(os.environ, {"NO_COLOR": "1"}),
            patch.object(sys, "stderr", err),
            track_batch("Updating", True) as (report, describe),
        ):
            assert report is not None and describe is not None
            report(0, 320)
            describe(SkillActivity("first", 319, fetching=True))
            for i in range(320):
                describe(SkillActivity(f"item-{i}"))
                report(i + 1, 320)
        frames = err.getvalue().splitlines()
        self.assertLess(len(frames), 32)
        self.assertIn("Fetching  first +319", err.getvalue())
        self.assertIn("Updating  item-0", err.getvalue())
        self.assertIn("320/320", frames[-1])

    def test_slow_activity_is_visible_before_the_next_progress_event(self) -> None:
        from threading import Event

        visible = Event()

        class WatchTerminal(Terminal):
            def write(self, text: str) -> int:
                if "slow-item" in text:
                    visible.set()
                return super().write(text)

        with (
            patch.object(sys, "stderr", WatchTerminal()),
            track_batch("Verifying", True) as (report, describe),
        ):
            assert report is not None and describe is not None
            report(0, 100)
            describe(SkillActivity("first"))
            report(1, 100)
            describe(SkillActivity("slow-item"))
            self.assertTrue(visible.wait(2))

    def test_find_keeps_markup_in_metadata_literal(self) -> None:
        output = self.render("--find", "literal", styled=True)
        self.assertIn("sample", output)
        self.assertIn(self.description, output)

    def test_color_is_disabled_for_no_color_and_dumb_terminals(self) -> None:
        for env in ({"NO_COLOR": "1"}, {"TERM": "dumb"}):
            with self.subTest(env=env), patch.dict(os.environ, env):
                self.assertIn("--find", self.render("--help"))
                self.assertIn(self.description, self.render("--find", "sample"))
                self.assertIn("Profile", self.render("profile", "list"))

    def test_narrow_terminal_keeps_profile_fields_and_verify_options_readable(self) -> None:
        with patch.dict(os.environ, {"COLUMNS": "38"}):
            profiles = self.render("profile", "list", styled=True)
            help_text = self.render("verify", "-h", styled=True)
        for label in ("Profile", "State", "Configured path", "Resolved path", "$CODEX_HOME/skills"):
            self.assertIn(label, profiles)
        for option in ("--compact", "--progress", "--no-progress"):
            self.assertIn(option, help_text)

    def test_json_compact_and_raw_documents_remain_plain(self) -> None:
        payload = json.loads(self.render("--json", "--find", "sample"))
        self.assertEqual(payload[0]["skills"][0]["description"], self.description)
        self.assertEqual(
            self.render("--compact", "--find", "sample"), f"demo\t[sample] {self.description}\n"
        )
        self.assertEqual(self.render("demo"), self.document)
