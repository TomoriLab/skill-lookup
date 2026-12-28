import subprocess
import sys

from .base import LookupCLI


class ManagementCLI(LookupCLI):
    def setUp(self) -> None:
        super().setUp()
        self.env.update(COLUMNS="80", NO_COLOR="1")

    def test_install_includes_are_reused_by_update(self) -> None:
        self.env["XDG_DATA_HOME"] = str(self.home / "custom-data")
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
        self.assertTrue((self.home / "custom-data/skill-lookup/skills/demo/SKILL.md").is_file())
        self.assertEqual(self.lookup("demo/docs/guide.md").stdout, "# Guide\n")
        note.write_text("updated\n", encoding="utf-8")
        updated = self.lookup("update", "demo", "--progress")
        self.assertIn("demo", updated.stderr)
        self.assertEqual(updated.stdout, "demo\tupdated local -> local\n")
        self.assertEqual(self.lookup("demo/extras/notes.md").stdout, "updated\n")
        self.assertIn("ok", self.lookup("verify", "demo").stdout)

    def progress_run(self, *args: str, total: int = 1) -> subprocess.CompletedProcess[str]:
        quiet = self.lookup(*args, "--no-progress")
        self.assertEqual(quiet.stderr, "")
        result = self.lookup(*args, "--progress")
        self.assertIn(f"{total}/{total}", result.stderr)
        self.assertNotIn("\x1b", result.stderr)
        self.assertEqual(result.stdout, quiet.stdout)
        return result

    def test_verify_progress_preserves_order_and_compact_failure_status(self) -> None:
        for name in ("alpha", "beta"):
            source = self.document(self.home / name / "SKILL.md", f"---\nname: {name}\n---\n")
            self.lookup("install", str(source.parent))
        args = ("verify", "beta", "alpha")
        self.assertEqual(self.lookup(*args).stderr, "")
        verified = self.progress_run(*args, total=2)
        self.assertEqual(verified.stdout, "beta\tok\nalpha\tok\n")
        self.assertRegex(verified.stderr, r"\b(beta|alpha)\b")

        self.document(self.home / ".local/share/skill-lookup/skills/alpha/SKILL.md", "changed\n")
        failed = self.lookup("verify", "alpha", "--compact", "--progress", check=False)
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(failed.stdout, "alpha\ttampered\tmodified=SKILL.md\n0/1 ok\n")
        self.assertIn("1/1", failed.stderr)
        self.assertIn("alpha", failed.stderr)

    def test_progress_keeps_pinned_update_and_json_audit_output_clean(self) -> None:
        import json

        source = self.document(self.home / "source/SKILL.md", "---\nname: demo\n---\n")
        self.lookup("install", str(source.parent), "--pin")
        skipped = self.progress_run("update")
        self.assertEqual(skipped.stdout, "demo\tskipped (pinned at local)\n")
        self.assertNotIn("demo", skipped.stderr)
        audit = self.progress_run("audit", "--json")
        self.assertIn("demo", audit.stderr)
        reports = json.loads(audit.stdout)
        self.assertEqual([report["name"] for report in reports], ["demo"])

    def test_auditing_current_directory_shows_only_its_name_on_stderr(self) -> None:
        self.document(self.home / "SKILL.md", "# Local\n")
        result = self.progress_run("audit", ".")
        self.assertIn(self.home.resolve().name, result.stderr)
        self.assertNotIn(str(self.home.resolve().parent), result.stderr)

    def test_migration_progress_leaves_the_summary_on_stdout(self) -> None:
        self.document(self.shared / "demo/SKILL.md", "---\nname: demo\n---\n")
        args = ("migrate", "--no-clean-symlinks")
        preview = self.lookup(*args, "--dry-run", "--no-progress")
        self.assertEqual(preview.stderr, "")
        result = self.lookup(*args, "--progress")
        self.assertIn("1/1", result.stderr)
        self.assertIn("demo", result.stderr)
        self.assertEqual(result.stdout, "moved=1 locked=1 removed_symlinks=0 skipped=0\n")

    def test_verify_does_not_load_lookup_or_audit_modules(self) -> None:
        probe = """
import sys
from skill_lookup.cli import main

status = main(["verify", "--compact"])
for name in ("skill_lookup.api", "skill_lookup.infrastructure.cache", "skill_lookup.domain.security"):
    if name in sys.modules:
        print(name)
sys.exit(status)
"""
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=self.home,
            env=self.env,
            capture_output=True,
            encoding="utf-8",
            check=True,
        )
        self.assertEqual(result.stdout, "0/0 ok\n")
