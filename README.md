# skill-lookup

[한국어](https://github.com/TomoriLab/skill-lookup/blob/main/README.ko.md) · [PyPI](https://pypi.org/project/skill-lookup/)

`skill-lookup` searches installed agent skills by name and description. Read the matching files or individual sections when you need them. You can also save repository findings locally and look them up while their declared inputs still match.

## Install

Version 0.3.0 requires Python 3.15 or later. Both standard and [free-threaded CPython](https://docs.python.org/3.15/howto/free-threading-python.html) are supported. Install the [PyPI package](https://pypi.org/project/skill-lookup/) with [uv](https://docs.astral.sh/uv/).

```sh
uv tool install --python 3.15 skill-lookup
skill-lookup --help
```

To install with pip inside a virtual environment, run `python -m pip install skill-lookup`.

**Upgrading to 0.3.0** — Built-in aliases have been removed. If you used a name to read multiple documents, define it in [`aliases.json`](#optional-aliases) or pass the paths together. Interactive commands now use color when supported and show the current skill during batch operations. Redirected output keeps its existing format.

```sh
uv tool install --python 3.15 --force git+https://github.com/TomoriLab/skill-lookup.git@main
skill-lookup --version
```

From a checkout, run `uv tool install .`. For SSH access, use `uv tool install git+ssh://git@github.com/TomoriLab/skill-lookup.git`.

If PowerShell cannot find the command, run `uv tool update-shell` and open a new terminal. Quote paths that contain spaces, for example `skill-lookup --search SQLite "C:\My Skills\guide.md"`.

## Find a skill

In a terminal, run `skill-lookup` or `skill-lookup -h` to see the command list. Results use color when supported. Set `NO_COLOR=1` to turn it off. Redirected output, `--compact`, `--json` and raw Markdown keep their plain formats.

Set `QUERY` and `OTHER_QUERY` to your search terms. For `SKILL` in the examples below, use a path from the first column of a `--compact` result.

```sh
skill-lookup --find "$QUERY"
skill-lookup --compact --find "$QUERY" --limit 3
skill-lookup --compact --find "$QUERY" --find "$OTHER_QUERY" --limit 2
skill-lookup --find "$QUERY" .agents/skills
```

By default, `--find` searches `$CODEX_HOME/skills` (usually `~/.codex/skills`), `SKILL_LOOKUP_DIRS` (path-separated environment variable), `~/.agents/skills`, and `$XDG_DATA_HOME/skill-lookup/skills` (usually `~/.local/share/skill-lookup/skills`). Specify directories to search only those roots.

If an agent auto-discovers `~/.agents/skills` and injects every skill into every prompt, move bulk skills to `~/.local/share/skill-lookup/skills` so they stay out of the system prompt while remaining searchable on demand via `skill-lookup`.

All query terms must appear in the name or description. Exact names rank first. By default, the CLI shows up to five results. When piped, each row contains the name, absolute path to `SKILL.md` and a description excerpt separated by tabs. Discovery skips the document body. Add `--status` to see the number of scanned and cached skills on stderr.

With `--compact`, the first column is a reusable lookup path. The second is a short excerpt. When names collide, the path identifies the specific file.

Repeat `--find` to run independent queries with one scan. The limit applies to each query. Results follow query order and each file appears once.

Add `--json` to `--find` or `--search` for machine-readable output instead of tab-separated rows. `--find` emits one object per query with `query` and `skills` (each with `name`, `path` and the full `description`), preserving the same deduping across queries. `--search` emits `terms` and `passages` (each with `path`, `heading` and the full passage `text`). `--json` cannot be combined with `--compact`.

## Read a skill or section

Pass skill names or Markdown paths in reading order. Each file appears once. Relative paths use the search order above. Use `--toc` to see headings and approximate token counts, then set `HEADING` to a title from the output. Repeat `--section` to read multiple sections.

```sh
skill-lookup --status "$SKILL"
skill-lookup --toc "$SKILL"
skill-lookup --section "$HEADING" "$SKILL"
skill-lookup --max-tokens 400 "$SKILL"
skill-lookup --search "$QUERY" "$SKILL"
skill-lookup --compact --search "$QUERY" "$SKILL"
```

`--max-tokens` estimates four characters per token for each file. If the first line exceeds the budget, the CLI cuts it at a complete grapheme. The truncation notice is separate.

### Optional aliases

There are no built-in aliases. To group documents under a name, create `$XDG_DATA_HOME/skill-lookup/aliases.json`. The default data home is `~/.local/share`. Set `paths` to a nonempty list of required paths. Use `optional` for paths to include when present. If the file named by `prefer` exists, a normal read returns only that file. Search and saved-result validation also include the other available paths.

```json
{
  "<alias>": {
    "paths": ["<required-path>"],
    "optional": ["<optional-path>"],
    "prefer": "<preferred-path>"
  }
}
```

## Manage skills with supply-chain checks

Set `SOURCE` to a repository URL or local directory, `SKILL_PATH` to the relative path within that source and `NAME` to the installed name.

```sh
skill-lookup migrate --dry-run
skill-lookup search "$SOURCE" "$QUERY" --compact
skill-lookup install "$SOURCE" --path "$SKILL_PATH" --pin
skill-lookup load "$NAME" --target gemini
skill-lookup unload "$NAME" --target gemini
skill-lookup verify --compact
skill-lookup audit --json
skill-lookup list --json
skill-lookup update --progress
```

For interactive batches, `update`, `verify`, `audit` and the import phase of `migrate` show the current skill on a [tqdm](https://tqdm.github.io/) progress bar on stderr. During `update`, `Fetching` marks a Git checkout and `Updating` marks work on an individual skill. `+N` counts other skills sharing that checkout or running in parallel.

The bar stays hidden by default for single skills, pipes, redirection, `--compact` and `--json`. Use `--progress` to show it or `--no-progress` to hide it.

`install` and `update` pin exact Git commit SHAs and SHA-256 content trees in `skills.lock.json`, disable Git hooks/submodules/symlinks during fetch, enforce HTTPS and optional `SKILL_LOOKUP_TRUSTED_SOURCES`, block Trojan Source and Unicode Tag (`U+E0000`–`U+E007F`) smuggling, detect capability escalation (rug pulls) across updates, and require `--allow-scripts` for skills containing executable scripts.

### Include shared files and directories

```sh
skill-lookup install "$SOURCE" --path "$SKILL_PATH" \
  --include shared/guides=references \
  --include templates/report.md=templates/report.md
skill-lookup update "$NAME"
skill-lookup verify "$NAME"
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

Use `--section` for an exact ATX heading and its subsections. If you do not know the heading, `--search` returns up to three matching passages using SQLite FTS5 with the trigram tokenizer. Changed files refresh on the next lookup. Run `skill-lookup --status "$SKILL"` to inspect cache use.

## Save and recall code locations

Run both commands from the same repository root. Set `FILE` to a repository-relative input, `RESULT` to the observation and `EVIDENCE` to how you verified it.

```sh
skill-lookup remember "$KEY" --file "$FILE" --skill "$SKILL" \
  --result "$RESULT" --evidence "$EVIDENCE"
skill-lookup recall "$KEY"
skill-lookup recall --search "$QUERY"
```

Exact recall returns the key, result and evidence. Search returns up to three current keys. Repeat `--file` and `--skill` for additional inputs. Include matching `--context` values on both commands for conditions such as a tool version. If a declared input changes or disappears, recall produces no output and exits with status 1. Changes outside those inputs are not tracked.

## Use on-demand discovery in Codex

If you see `Exceeded skills context budget`, confirm that `skill-lookup --version` reports 0.3.0 or later and try the search examples first. Add the following guidance to `~/.codex/AGENTS.md`.

```markdown
Use `skill-lookup --compact --find "keywords"` for unfamiliar skills. Read selected paths from the first column.
Read related documents together with `skill-lookup PATH1 PATH2`.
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

The CLI runs lookups asynchronously. In Python, install the package in your application's environment. Use one client per event loop. `find_many` scans the catalog once for all queries. `read` deduplicates paths and returns results in input order, with up to four concurrent workers by default.

```python
import asyncio
import sys

from skill_lookup.api import AsyncSkillLookup


async def main() -> None:
    lookup = AsyncSkillLookup(max_concurrency=4)
    reports = await lookup.find_many(sys.argv[1:], limit=1)
    paths = [skill.location for report in reports for skill in report.skills]
    if paths:
        for document in await lookup.read(*paths):
            print(document.text, end="")


asyncio.run(main())
```

The client also exposes `find`, `search`, `remember`, `recall` and `search_memories`. Each worker opens and closes its own SQLite connection.

## Development

`cli.py` dispatches requests to [Typer](https://typer.tiangolo.com/) commands in `commands/`. The async client in `api.py` handles lookups. `application/manager.py` exposes `SkillManager`, with installation and batch processing in `application/management/`. The `domain/` package contains ranking, Markdown and dependency rules. The `infrastructure/` package handles files, configuration and SQLite. Output formatting lives in `presentation/`. CLI tests live in `tests/cli/`.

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
