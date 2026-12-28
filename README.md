# skill-lookup

[한국어](https://github.com/TomoriLab/skill-lookup/blob/main/README.ko.md) · [PyPI](https://pypi.org/project/skill-lookup/)

`skill-lookup` searches installed Codex skills by name and description. Read the matching files or individual sections when you need them. You can also save repository findings locally and look them up while their declared inputs still match.

## Install

Version 0.2.3 requires Python 3.15 or later. Both standard and [free-threaded CPython](https://docs.python.org/3.15/howto/free-threading-python.html) are supported. Install the [PyPI package](https://pypi.org/project/skill-lookup/) with [uv](https://docs.astral.sh/uv/).

```sh
uv tool install --python 3.15 skill-lookup
skill-lookup --help
```

To install with pip inside a virtual environment, run `python -m pip install skill-lookup`.

**Version 0.2.3** adds `--json` output for `--find` and `--search`, built-in `pi` and `choco-pi` agent profiles, and a unified `skill-lookup -h` that lists lookup options and management commands together. Earlier releases added `--find`, `--compact`, `--limit`, `--version`, the async API and the optional `humanize-korean` integration.

```sh
uv tool install --python 3.15 --force git+https://github.com/TomoriLab/skill-lookup.git@main
skill-lookup --version
```

From a checkout, run `uv tool install .`. For SSH access, use `uv tool install git+ssh://git@github.com/TomoriLab/skill-lookup.git`.

If PowerShell cannot find the command, run `uv tool update-shell` and open a new terminal. Quote paths that contain spaces, for example `skill-lookup --search SQLite "C:\My Skills\guide.md"`.

## Find a skill

```sh
skill-lookup --find "linux kernel"
skill-lookup --compact --find "linker" --limit 3
skill-lookup --compact --find "clang" --find "dynamic linking" --limit 2
skill-lookup --find "build" .agents/skills
```

By default, `--find` searches `$CODEX_HOME/skills` (usually `~/.codex/skills`), `SKILL_LOOKUP_DIRS` (path-separated environment variable), `~/.agents/skills`, and `$XDG_DATA_HOME/skill-lookup/skills` (usually `~/.local/share/skill-lookup/skills`). Specify directories to search only those roots.

If an agent auto-discovers `~/.agents/skills` and injects every skill into every prompt, move bulk skills to `~/.local/share/skill-lookup/skills` so they stay out of the system prompt while remaining searchable on demand via `skill-lookup`.

All query terms must appear in the name or description. Exact names rank first. The default output contains up to five tab-separated rows with the name, absolute path to `SKILL.md` and a description excerpt. Discovery skips the document body. Add `--status` to see the number of scanned and cached skills on stderr.

With `--compact`, the first column is a reusable lookup path. The second is a short excerpt. When names collide, the path identifies the specific file.

Repeat `--find` to run independent queries with one scan. The limit applies to each query. Results follow query order and each file appears once.

Add `--json` to `--find` or `--search` for machine-readable output instead of tab-separated rows. `--find` emits one object per query with `query` and `skills` (each with `name`, `path` and the full `description`), preserving the same deduping across queries. `--search` emits `terms` and `passages` (each with `path`, `heading` and the full passage `text`). `--json` cannot be combined with `--compact`.

## Read a skill or section

```sh
skill-lookup ko-writing clang dynamic-linking
skill-lookup --toc clang
skill-lookup --section 'Workflow' --section 'Triggers' clang
skill-lookup --max-tokens 400 clang
skill-lookup --search 'RUNPATH' dynamic-linking
skill-lookup --compact --search 'RUNPATH' dynamic-linking
```

Combine names and Markdown paths in reading order. Each file appears once. Relative names resolve under `$CODEX_HOME/skills`, `SKILL_LOOKUP_DIRS`, `~/.agents/skills`, and `$XDG_DATA_HOME/skill-lookup/skills` in that order. Use `--toc` to inspect headings with approximate token counts before reading specific sections, repeat `--section` to read multiple sections in one call, or set `--max-tokens` to cap output size.

### Korean writing

With the CLI from this checkout, install [ko-writing-core](https://github.com/TomoriLab/skills/tree/main/skills/ko-writing-core) to shorten routine lookups. The published 0.2.3 CLI uses the original bundle. Check the headings with `skill-lookup --toc ko-writing` after installation.

```sh
skill-lookup install https://github.com/TomoriLab/skills.git --path skills/ko-writing-core --pin
skill-lookup verify ko-writing-core
skill-lookup ko-writing
skill-lookup --section "Citation integrity" effective-writing/references/base-writing.md
skill-lookup ko-writing-full
```

With the core installed, `ko-writing` reads just that skill. Request a section for a specific question or follow the core's guidance for documents and style edits. Without the core, `ko-writing` keeps its original behavior.

`ko-writing-full` reads the original bundle regardless of the core. It requires `effective-writing`, its base guide and `ai-slop-thresher`, and includes [humanize-korean](https://github.com/epoko77-ai/im-not-ai) when installed. Install these separately. Searches and saved results for `ko-writing` still cover all installed bundle members. Adding, editing or removing one invalidates dependent results.

## Manage skills with supply-chain checks

```sh
skill-lookup migrate --dry-run
skill-lookup search https://github.com/TomoriLab/example.git "clang" --compact
skill-lookup install https://github.com/TomoriLab/example.git --path skills/clang --pin
skill-lookup load clang --target gemini
skill-lookup unload --all
skill-lookup verify --compact
skill-lookup audit --compact
skill-lookup list --json
skill-lookup update
```

`install` and `update` pin exact Git commit SHAs and SHA-256 content trees in `skills.lock.json`, disable Git hooks/submodules/symlinks during fetch, enforce HTTPS and optional `SKILL_LOOKUP_TRUSTED_SOURCES`, block Trojan Source and Unicode Tag (`U+E0000`–`U+E007F`) smuggling, detect capability escalation (rug pulls) across updates, and require `--allow-scripts` for skills containing executable scripts.

### Include shared files and directories

```sh
skill-lookup install ./collection --path skills/demo \
  --include shared/guides=references \
  --include templates/report.md=templates/report.md
skill-lookup update demo
skill-lookup verify demo
```

Repeat `--include SOURCE=DEST` for resources outside the skill directory. Resolve `SOURCE` from the repository or local source root and `DEST` from the staged skill. Use relative paths with forward slashes. An explicit mapping can replace a regular file, including a placeholder. Existing directories, overlapping destinations, links, parent traversal, Git metadata and overwriting the root `SKILL.md` are rejected.

The CLI audits and hashes the assembled tree before installation. Scripts still require `--allow-scripts`. The local lockfile records mappings for updates and version pins. To change the mappings, reinstall with the complete new list. Without `--include`, installation copies just the selected skill.

## Agent Profiles & Meta-Skill Bootstrap

```sh
skill-lookup profile list
skill-lookup profile add cursor "~/.cursor/skills"
skill-lookup bootstrap install --target all
skill-lookup bootstrap status --target all
```

Agent skill directories are resolved from configurable profiles (`~/.local/share/skill-lookup/profiles.json`; see [examples/profiles.json](examples/profiles.json)). Built-in profiles cover `agents`, `gemini`, `claude`, `codex`, `pi` (`$PI_CODING_AGENT_DIR/skills`, default `~/.pi/agent/skills`) and `choco-pi` (`$CHOCO_PI_HOME/agent/skills`, default `~/.choco-pi/agent/skills`), so `load`, `unload`, `active` and `bootstrap` accept `--target pi` or `--target choco-pi`. Use `bootstrap` to install and maintain `skill-lookup/SKILL.md` as the sole auto-discovered meta-skill across agents.

See [docs/api.md](docs/api.md) ([한국어](docs/api.ko.md)) for the full Python API reference.

Use `--section` for an exact ATX heading and its subsections. If you do not know the heading, `--search` returns up to three matching passages using SQLite FTS5 with the trigram tokenizer. Changed files refresh on the next lookup. Run `skill-lookup --status clang` to inspect cache use.

## Save and recall code locations

Run these commands from the same repository root. The example tracks the location of a compiler invocation in a Swift Wayland project.

```sh
rg -n 'check_output.*ImportedProtocolProbe' Scripts/verify-imported-protocols.py
skill-lookup remember probe-launch \
  --file Scripts/verify-imported-protocols.py --skill dynamic-linking \
  --result 'verify-imported-protocols.py invokes ImportedProtocolProbe in debug and release builds.' \
  --evidence 'Two check_output calls pass the ImportedProtocolProbe path.'
skill-lookup recall probe-launch
skill-lookup recall --search 'ImportedProtocolProbe'
```

Exact recall returns the key, result and evidence. Search returns up to three current keys. Repeat `--file` and `--skill` for additional inputs. Include matching `--context` values on both commands for conditions such as a tool version. If a declared input changes or disappears, recall produces no output and exits with status 1. Changes outside those inputs are not tracked.

## Use on-demand discovery in Codex

If you see `Exceeded skills context budget`, confirm that `skill-lookup --version` reports 0.2.3 or later and try the search examples first. Add the following guidance to `~/.codex/AGENTS.md`.

```markdown
Use `skill-lookup --compact --find "keywords"` for unfamiliar skills. Read selected paths from the first column.
Bundle related skills in one lookup, for example `skill-lookup ko-writing clang dynamic-linking`.
Use `--section` for a known heading or `--compact --search` to locate it.
Use recall for navigation. Reproduce failures through the original entry point and repeat the test after the fix.
```

Then disable [automatic skill instructions](https://developers.openai.com/codex/config-reference/#configtoml) in `~/.codex/config.toml`. Add the key to the existing `[skills]` table if present. If you set `CODEX_HOME`, edit both files there.

```toml
[skills]
include_instructions = false
```

New sessions start without the full skill list. Pass project or plugin directories explicitly to `--find`.

## Async Python API

The CLI runs all operations asynchronously by default. In Python, install the package in your application's environment. Use one client per event loop. `find_many` scans the catalog once for all queries. `read` deduplicates paths and returns results in input order, with up to four concurrent workers by default.

```python
import asyncio

from skill_lookup.api import AsyncSkillLookup


async def main() -> None:
    lookup = AsyncSkillLookup(max_concurrency=4)
    reports = await lookup.find_many(["clang", "dynamic linking"], limit=1)
    paths = [skill.location for report in reports for skill in report.skills]
    if paths:
        for document in await lookup.read(*paths):
            print(document.text, end="")


asyncio.run(main())
```

The client also exposes `find`, `search`, `remember`, `recall` and `search_memories`. Each worker opens and closes its own SQLite connection.

## Development

The [Typer](https://typer.tiangolo.com/) commands in `cli.py` call the async client in `api.py`. The `domain/` package contains ranking, Markdown and dependency rules. The `application/` package defines the use cases and storage interfaces. The `infrastructure/` package implements those interfaces with files and SQLite. Output formatting lives in `presentation.py`.

Start with a failing test for the behavior you want to change. Test rules in isolation and verify the command with the installed CLI. Run [Ruff](https://docs.astral.sh/ruff/) for linting and formatting and [ty](https://docs.astral.sh/ty/) for type checking.

```sh
uv sync --locked --python 3.15
uv run --locked python -m unittest discover -s tests
uv run --isolated --locked --python 3.15t python -m unittest discover -s tests
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked ty check --error-on-warning
```

[BSD 3-Clause license](https://github.com/TomoriLab/skill-lookup/blob/main/LICENSE)
