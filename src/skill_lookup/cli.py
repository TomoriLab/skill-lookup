#!/usr/bin/env python3
# BSD 3-Clause License
#
# Copyright (c) 2026 Euiseo Cha <escha@zeroday0619.dev>
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice, this
#    list of conditions and the following disclaimer.
#
# 2. Redistributions in binary form must reproduce the above copyright notice,
#    this list of conditions and the following disclaimer in the documentation
#    and/or other materials provided with the distribution.
#
# 3. Neither the name of the copyright holder nor the names of its contributors
#    may be used to endorse or promote products derived from this software
#    without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
# DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
# FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
# DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
# SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
# CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
# OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
# OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

"""Find installed skills and read selected Markdown documents."""

import os
import sys
from collections.abc import Awaitable, Callable, Sequence
from functools import wraps
from pathlib import Path
from typing import Annotated
lazy import asyncio
lazy import json
lazy import sqlite3

import typer
from typer.main import get_command

lazy from skill_lookup.api import AsyncSkillLookup, InvalidRequest
lazy from skill_lookup.domain.memory import Dependencies
lazy from skill_lookup.presentation import Renderer

__version__ = "0.2.1"


def _application() -> typer.Typer:
    return typer.Typer(
        add_completion=False,
        pretty_exceptions_enable=False,
        rich_markup_mode=None,
        context_settings={"help_option_names": ["-h", "--help"]},
    )


# A variadic list of skills and a subcommand cannot share the same positional slot.
app = _application()
memory_app = _application()


def _as_command[**P](operation: Callable[P, Awaitable[None]]) -> Callable[P, None]:
    """Connect Typer callbacks to the async API without changing their signatures."""

    @wraps(operation)
    def run(*args: P.args, **kwargs: P.kwargs) -> None:
        try:
            asyncio.run(operation(*args, **kwargs))
        except InvalidRequest as error:
            raise typer.BadParameter(str(error)) from error

    return run


RepoOption = Annotated[
    Path, typer.Option("--repo", exists=True, file_okay=False, help="Repository root")
]
ContextOption = Annotated[
    list[str] | None, typer.Option("--context", help="Additional condition, e.g. a tool version")
]


def _nonblank(**values: str | None) -> None:
    for field, value in values.items():
        if value is not None and not value.strip():
            raise typer.BadParameter(f"{field} must not be blank")


@memory_app.command()
@_as_command
async def remember(
    key: Annotated[str, typer.Argument(help="Key for the saved result")],
    result: Annotated[str, typer.Option(help="Verified observation")],
    evidence: Annotated[str, typer.Option(help="How the result was verified")],
    files: Annotated[list[str], typer.Option("--file", help="Repository-relative input file")],
    skills: Annotated[
        list[str], typer.Option("--skill", help="Installed skill or Markdown reference")
    ],
    repo: RepoOption = Path("."),
    context: ContextOption = None,
) -> None:
    """Save a result with its inputs and evidence."""
    _nonblank(key=key, result=result, evidence=evidence)
    dependencies = Dependencies.collect(files, skills, context or ())
    await AsyncSkillLookup().remember(key, dependencies, result, evidence, repo=repo)


@memory_app.command()
@_as_command
async def recall(
    key: Annotated[str | None, typer.Argument(help="Saved result key")] = None,
    search: Annotated[
        str | None, typer.Option(help="Find up to three current keys with FTS5")
    ] = None,
    repo: RepoOption = Path("."),
    files: Annotated[list[str] | None, typer.Option("--file", help="Filter by input files")] = None,
    skills: Annotated[
        list[str] | None, typer.Option("--skill", help="Filter by installed skills")
    ] = None,
    context: ContextOption = None,
) -> None:
    """Recall a current result or search for its key."""
    _nonblank(key=key, search=search)
    if (key is None) == (search is None):
        raise typer.BadParameter("provide exactly one key or --search")
    dependencies = Dependencies.collect(files or (), skills or (), context or ())
    client = AsyncSkillLookup()
    if search is not None:
        keys = await client.search_memories(search, dependencies, repo=repo)
        if not keys:
            raise typer.Exit(1)
        for candidate in keys:
            print(json.dumps({"key": candidate}, ensure_ascii=False))
    elif key is not None:
        hit = await client.recall(key, dependencies, repo=repo)
        if hit is None:
            raise typer.Exit(1)
        print(
            json.dumps(
                {"key": hit.key, "result": hit.result, "evidence": hit.evidence}, ensure_ascii=False
            )
        )


@app.command(
    epilog="Use 'skill-lookup remember --help' or 'skill-lookup recall --help' for saved results."
)
@_as_command
async def lookup(
    paths: Annotated[
        list[str] | None,
        typer.Argument(help="Skill names, Markdown paths or directories for --find"),
    ] = None,
    find: Annotated[
        list[str] | None,
        typer.Option(help="Find skills by name and description. Repeat to share a scan."),
    ] = None,
    limit: Annotated[
        int | None, typer.Option(min=1, help="Maximum results per --find query (default: 5)")
    ] = None,
    compact: Annotated[
        bool, typer.Option("--compact", help="Show reusable paths and short excerpts")
    ] = False,
    search: Annotated[str | None, typer.Option(help="Find up to three matching sections")] = None,
    section: Annotated[
        str | None, typer.Option(help="Read an exact ATX heading and its subsections")
    ] = None,
    status: Annotated[bool, typer.Option("--status", help="Report cache usage on stderr")] = False,
    version: Annotated[bool, typer.Option("--version", help="Show the installed version")] = False,
) -> None:
    """Find installed skills and read selected Markdown documents."""
    if version:
        print(f"skill-lookup {__version__}")
        return
    find = find or None
    if sum(value is not None for value in (find, search, section)) > 1:
        raise typer.BadParameter("choose only one of --find, --search and --section")
    if compact and find is None and search is None:
        raise typer.BadParameter("--compact requires --find or --search")
    if limit is not None and find is None:
        raise typer.BadParameter("--limit requires --find")
    if find is None and not paths:
        raise typer.BadParameter("provide a skill name or Markdown path")
    client = AsyncSkillLookup()
    renderer = Renderer(client.files.compact_target if compact else None)
    if find:
        queries = list(dict.fromkeys(" ".join(text.casefold().split()) for text in find))
        if "" in queries:
            raise typer.BadParameter("--find requires at least one word")
        reports = await client.find_many(
            queries, roots=[Path(name) for name in paths or ()], limit=limit or 5
        )
        if status:
            report = reports[0]
            print(f"{report.scanned} skills, {report.cached} cached", file=sys.stderr)
        seen: set[str] = set()
        for query, report in zip(queries, reports, strict=True):
            terms = query.split()
            for skill in report.skills:
                if skill.location not in seen:
                    seen.add(skill.location)
                    print(renderer.skill(skill, terms))
        return

    if search is not None:
        result = await client.search(search, *(paths or ()))
        for passage in result.passages:
            print(renderer.passage(passage, result.terms))
        return

    for reading in await client.read(*(paths or ()), section=section):
        if status:
            print(reading.status, reading.name, file=sys.stderr)
        # Windows text output already translates LF to CRLF.
        text = reading.text.replace("\r\n", "\n") if os.name == "nt" else reading.text
        print(text, end="")


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    command = memory_app if args and args[0] in {"remember", "recall"} else app
    try:
        get_command(command).main(args=args, prog_name="skill-lookup")
    except SystemExit as exit_status:
        return exit_status.code if isinstance(exit_status.code, int) else 1
    except (OSError, ValueError, sqlite3.Error) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    raise SystemExit(main())
