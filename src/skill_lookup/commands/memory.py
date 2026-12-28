"""Save and recall observations with declared input dependencies."""

from pathlib import Path
from typing import Annotated
lazy import json

import typer

from skill_lookup.commands.common import application, as_command
lazy from skill_lookup.api import AsyncSkillLookup
lazy from skill_lookup.domain.memory import Dependencies

memory_app = application()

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
@as_command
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
@as_command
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
