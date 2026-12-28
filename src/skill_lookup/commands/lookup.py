"""Find, read and search skill documents."""

import os
import sys
from functools import partial
from pathlib import Path
from typing import Annotated
lazy import json

import typer

from skill_lookup import __version__
from skill_lookup.commands import MANAGE_COMMANDS, MEMORY_COMMANDS
from skill_lookup.commands.common import application, as_command
lazy from skill_lookup.api import AsyncSkillLookup
lazy from skill_lookup.presentation import Renderer, passage_excerpt, skill_excerpt, terminal

app = application()


@app.command(
    epilog="Use 'skill-lookup remember --help' or 'skill-lookup recall --help' for saved results."
)
@as_command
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
        list[str] | None,
        typer.Option(help="Read exact ATX headings and their subsections. Repeat for multiple."),
    ] = None,
    toc: Annotated[
        bool, typer.Option("--toc", help="Show only Markdown headings with token hints")
    ] = False,
    max_tokens: Annotated[
        int | None,
        typer.Option("--max-tokens", min=1, help="Cap output at approximate token budget"),
    ] = None,
    fuzzy: Annotated[
        bool,
        typer.Option("--fuzzy", help="Allow BM25F partial-match fallback when --find has 0 hits"),
    ] = False,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON for --find or --search")
    ] = False,
    status: Annotated[bool, typer.Option("--status", help="Report cache usage on stderr")] = False,
    version: Annotated[bool, typer.Option("--version", help="Show the installed version")] = False,
) -> None:
    """Find installed skills and read selected Markdown documents."""
    if version:
        terminal.message(f"skill-lookup {__version__}")
        return
    find = find or None
    section = section or None
    if sum(value is not None for value in (find, search, section)) + int(toc) > 1:
        raise typer.BadParameter("choose only one of --find, --search, --section and --toc")
    if compact and find is None and search is None:
        raise typer.BadParameter("--compact requires --find or --search")
    if as_json and find is None and search is None:
        raise typer.BadParameter("--json requires --find or --search")
    if as_json and compact:
        raise typer.BadParameter("--json cannot be combined with --compact")
    if limit is not None and find is None:
        raise typer.BadParameter("--limit requires --find")
    if find is None and not paths:
        raise typer.BadParameter("provide a skill name or Markdown path")
    client = AsyncSkillLookup()
    renderer = Renderer(
        partial(client.files.compact_target, reserved=MANAGE_COMMANDS | MEMORY_COMMANDS)
        if compact
        else None
    )
    if find:
        queries = list(dict.fromkeys(" ".join(text.casefold().split()) for text in find))
        if "" in queries:
            raise typer.BadParameter("--find requires at least one word")
        reports = await client.find_many(
            queries, roots=[Path(name) for name in paths or ()], limit=limit or 5, fuzzy=fuzzy
        )
        if status:
            report = reports[0]
            print(f"{report.scanned} skills, {report.cached} cached", file=sys.stderr)
        seen: set[str] = set()
        payload = []
        for query, report in zip(queries, reports, strict=True):
            terms = query.split()
            unique = []
            for skill in report.skills:
                if skill.location not in seen:
                    seen.add(skill.location)
                    unique.append(skill)
            if as_json:
                skills = [
                    {"name": skill.name, "path": skill.location, "description": skill.description}
                    for skill in unique
                ]
                payload.append({"query": query, "skills": skills})
            elif not compact and sys.stdout.isatty():
                terminal.matches(
                    query,
                    [(s.name, s.location, skill_excerpt(s, terms)) for s in unique],
                )
            else:
                for skill in unique:
                    print(renderer.skill(skill, terms))
        if as_json:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        return

    if search is not None:
        result = await client.search(search, *(paths or ()))
        if as_json:
            print(
                json.dumps(
                    {
                        "terms": list(result.terms),
                        "passages": [
                            {
                                "path": str(passage.path),
                                "heading": passage.heading,
                                "text": passage.body,
                            }
                            for passage in result.passages
                        ],
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
            return
        if not compact and sys.stdout.isatty():
            terminal.matches(
                search,
                [
                    (p.heading, str(p.path), passage_excerpt(p, result.terms))
                    for p in result.passages
                ],
            )
        else:
            for passage in result.passages:
                print(renderer.passage(passage, result.terms))
        return

    for reading in await client.read(
        *(paths or ()), section=section, toc=toc, max_tokens=max_tokens
    ):
        if status:
            print(reading.status, reading.name, file=sys.stderr)
        # Windows text output already translates LF to CRLF.
        text = reading.text.replace("\r\n", "\n") if os.name == "nt" else reading.text
        print(text, end="")
