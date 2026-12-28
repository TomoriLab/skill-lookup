from pathlib import Path

from .base import LookupCLI


class DiscoveryCLI(LookupCLI):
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

    def test_compact_descriptions_stop_before_a_partial_emoji(self) -> None:
        prefix = "a" * 76
        description = prefix + "👩🏽‍💻" + "z" * 90
        self.document(
            self.skills / "alpha/SKILL.md",
            f"---\nname: alpha\ndescription: {description}\n---\n",
        )
        for args in (("--compact", "--find", "alpha"), ("search", str(self.skills), "--compact")):
            with self.subTest(args=args):
                result = self.lookup(*args)
                self.assertEqual(result.stdout.rsplit("\t", 1)[-1], prefix + "...\n")
        self.assertIn(description, self.lookup("--json", "--find", "alpha").stdout)

    def test_compact_find_keeps_the_match_after_casefold_expansion(self) -> None:
        description = "ß" * 70 + "NEEDLE" + "x" * 100
        self.document(self.skills / "demo/SKILL.md", f"---\ndescription: {description}\n---\n")
        self.assertIn("NEEDLE", self.lookup("--compact", "--find", "needle").stdout)
