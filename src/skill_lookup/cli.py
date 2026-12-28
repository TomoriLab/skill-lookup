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
from typer._click.core import Context
from typer.main import get_command

lazy from skill_lookup.api import AsyncSkillLookup, InvalidRequest
lazy from skill_lookup.application.manager import SecurityBlockError, SkillManager
lazy from skill_lookup.domain.memory import Dependencies
lazy from skill_lookup.presentation import Renderer

__version__ = "0.2.3"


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
manage_app = _application()

_MANAGE_COMMANDS = frozenset(
    {
        "install",
        "update",
        "remove",
        "list",
        "verify",
        "pin",
        "search",
        "migrate",
        "load",
        "unload",
        "active",
        "audit",
        "bootstrap",
        "profile",
    }
)


def _manager() -> SkillManager:
    client = AsyncSkillLookup()
    return SkillManager(client.files.store)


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
        print(f"skill-lookup {__version__}")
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
    renderer = Renderer(client.files.compact_target if compact else None)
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
            if as_json:
                skills = []
                for skill in report.skills:
                    if skill.location in seen:
                        continue
                    seen.add(skill.location)
                    skills.append(
                        {
                            "name": skill.name,
                            "path": skill.location,
                            "description": skill.description,
                        }
                    )
                payload.append({"query": query, "skills": skills})
                continue
            for skill in report.skills:
                if skill.location not in seen:
                    seen.add(skill.location)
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


@manage_app.command("install")
def install_skill(
    source: Annotated[str, typer.Argument(help="Git URL or local path")],
    path: Annotated[str | None, typer.Option("--path", help="Skill path inside repository")] = None,
    includes: Annotated[
        list[str] | None,
        typer.Option(
            "--include",
            metavar="SOURCE=DEST",
            help="Copy a repository file or directory into the skill. Repeatable.",
        ),
    ] = None,
    name: Annotated[
        str | None, typer.Option("--name", help="Override installed skill name")
    ] = None,
    ref: Annotated[str | None, typer.Option("--ref", help="Git branch, tag or commit SHA")] = None,
    pin: Annotated[bool, typer.Option("--pin", help="Pin skill to this version")] = False,
    allow_scripts: Annotated[
        bool, typer.Option("--allow-scripts", help="Allow installing skills with scripts")
    ] = False,
    trust: Annotated[
        bool, typer.Option("--trust", help="Allow untrusted sources or high-risk findings")
    ] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Overwrite existing skill directory")
    ] = False,
    verify_signature: Annotated[
        bool, typer.Option("--verify-signature", help="Require valid Git commit signature")
    ] = False,
) -> None:
    """Install a skill into the local store with supply-chain checks."""
    locked, report = _manager().install(
        source,
        skill_path=path,
        includes=includes or (),
        name=name,
        ref=ref,
        pin=pin,
        allow_scripts=allow_scripts,
        trust=trust,
        force=force,
        verify_signature=verify_signature,
    )
    pin_tag = " [pinned]" if locked.pinned else ""
    print(
        f"installed {locked.name} ({locked.commit[:12]}){pin_tag} sha256:{locked.tree_sha256[:12]}"
    )
    if report.findings:
        print(f"audit: {len(report.findings)} finding(s)", file=sys.stderr)


@manage_app.command("update")
def update_skills(
    names: Annotated[
        list[str] | None, typer.Argument(help="Skills to update (default: all)")
    ] = None,
    force: Annotated[bool, typer.Option("--force", help="Also update pinned skills")] = False,
    allow_scripts: Annotated[
        bool, typer.Option("--allow-scripts", help="Allow updated skills with new scripts")
    ] = False,
    trust: Annotated[
        bool, typer.Option("--trust", help="Allow untrusted sources or high-risk findings")
    ] = False,
) -> None:
    """Update managed skills from their recorded sources."""
    for skill_name, outcome in _manager().update(
        names or (), force=force, allow_scripts=allow_scripts, trust=trust
    ):
        print(f"{skill_name}\t{outcome}")


@manage_app.command("remove")
def remove_skill(
    name: Annotated[str, typer.Argument(help="Installed skill name to remove")],
) -> None:
    """Remove an installed skill and its lockfile entry."""
    _manager().remove(name)
    print(f"removed {name}")


@manage_app.command("list")
def list_skills(
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable ASBOM JSON output")
    ] = False,
) -> None:
    """List skills managed in the local lockfile."""
    items = _manager().list_skills()
    if as_json:
        print(json.dumps([item.to_dict() for item in items], indent=2, ensure_ascii=False))
        return
    for item in items:
        pin_tag = "pinned" if item.pinned else "floating"
        print(
            f"{item.name}\t{item.ref}\t{item.commit[:12]}\t{pin_tag}\tsha256:{item.tree_sha256[:12]}"
        )


@manage_app.command("verify")
def verify_skills(
    names: Annotated[
        list[str] | None, typer.Argument(help="Skills to verify (default: all)")
    ] = None,
    compact: Annotated[
        bool,
        typer.Option("--compact", help="Print a 1-line summary when healthy and only failures"),
    ] = False,
) -> None:
    """Verify installed skills against recorded SHA-256 digests."""
    results = _manager().verify(names or ())
    failed = False
    passed = 0
    for item in results:
        if item.ok:
            passed += 1
            if not compact:
                print(f"{item.name}\tok")
        else:
            failed = True
            details = []
            if item.modified:
                details.append(f"modified={','.join(item.modified)}")
            if item.missing:
                details.append(f"missing={','.join(item.missing)}")
            if item.extra:
                details.append(f"extra={','.join(item.extra)}")
            suffix = f"\t{' '.join(details)}" if details else ""
            print(f"{item.name}\t{item.status}{suffix}")
    if compact:
        print(f"{passed}/{len(results)} ok")
    if failed:
        raise typer.Exit(1)


@manage_app.command("pin")
def pin_skill(
    name: Annotated[str, typer.Argument(help="Managed skill name")],
    ref: Annotated[
        str | None, typer.Option("--ref", help="Switch to and pin a specific ref")
    ] = None,
    unpin: Annotated[bool, typer.Option("--unpin", help="Remove version pin")] = False,
) -> None:
    """Pin or unpin a managed skill version."""
    updated = _manager().pin(name, ref=ref, unpin=unpin)
    state = "pinned" if updated.pinned else "unpinned"
    print(f"{updated.name}\t{state}\t{updated.ref}\t{updated.commit[:12]}")


@manage_app.command("search")
def search_remote_skills(
    source: Annotated[str, typer.Argument(help="Git URL or local path to inspect")],
    query: Annotated[str, typer.Argument(help="Optional search terms")] = "",
    ref: Annotated[str | None, typer.Option("--ref", help="Git branch, tag or commit SHA")] = None,
    limit: Annotated[int, typer.Option("--limit", min=1, help="Maximum results to display")] = 20,
    compact: Annotated[
        bool, typer.Option("--compact", help="Truncate descriptions to save tokens")
    ] = False,
    trust: Annotated[bool, typer.Option("--trust", help="Allow untrusted sources")] = False,
) -> None:
    """Inspect skills available in a remote Git repository or local directory."""
    for item in _manager().search_source(source, query, ref=ref, trust=trust)[:limit]:
        desc = item.description
        if compact and len(desc) > 80:
            desc = desc[:77].rstrip() + "..."
        print(f"{item.name}\t{item.skill_path}\t{desc}")


@manage_app.command("migrate")
def migrate_environment(
    agents_dir: Annotated[
        Path | None,
        typer.Option("--agents-dir", help="Legacy .agents directory (default: ~/.agents)"),
    ] = None,
    clean_symlinks: Annotated[
        bool,
        typer.Option("--clean-symlinks/--no-clean-symlinks", help="Remove auto-discovery symlinks"),
    ] = True,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview migration without modifying files")
    ] = False,
) -> None:
    """Migrate legacy ~/.agents/skills and symlinks into the skill-lookup store."""
    report = _manager().migrate(
        agents_dir=agents_dir, clean_symlinks=clean_symlinks, dry_run=dry_run
    )
    prefix = "[dry-run] " if report.dry_run else ""
    print(
        f"{prefix}moved={len(report.moved)} locked={len(report.imported_lock)} "
        f"removed_symlinks={len(report.removed_symlinks)} skipped={len(report.skipped)}"
    )


@manage_app.command("load")
def load_skills_cmd(
    names: Annotated[list[str], typer.Argument(help="Skill names to load into active directory")],
    target: Annotated[
        str,
        typer.Option(
            "--target", help="Target directory: agents, gemini, claude, codex, pi, choco-pi, all"
        ),
    ] = "agents",
    no_verify: Annotated[
        bool, typer.Option("--no-verify", help="Skip SHA-256 verification before loading")
    ] = False,
) -> None:
    """Load (activate) only the needed skills on demand."""
    loaded = _manager().load_skills(names, target=target, verify=not no_verify)
    print(f"loaded ({target}): {', '.join(loaded)}")


@manage_app.command("unload")
def unload_skills_cmd(
    names: Annotated[list[str] | None, typer.Argument(help="Skill names to unload")] = None,
    unload_all: Annotated[bool, typer.Option("--all", help="Unload all active skills")] = False,
    target: Annotated[
        str,
        typer.Option(
            "--target", help="Target directory: agents, gemini, claude, codex, pi, choco-pi, all"
        ),
    ] = "all",
) -> None:
    """Unload (deactivate) skills when no longer needed."""
    unloaded = _manager().unload_skills(names or (), unload_all=unload_all, target=target)
    if unloaded:
        print(f"unloaded: {', '.join(unloaded)}")
    else:
        print("unloaded: none")


@manage_app.command("active")
def active_skills_cmd(
    target: Annotated[
        str,
        typer.Option(
            "--target", help="Target directory: agents, gemini, claude, codex, pi, choco-pi, all"
        ),
    ] = "all",
) -> None:
    """List currently loaded (active) skills."""
    items = _manager().active_skills(target=target)
    if not items:
        print("active: none")
        return
    for name, directory in items:
        print(f"{name}\t{directory}")


@manage_app.command("audit")
def audit_skills_cmd(
    targets: Annotated[
        list[str] | None, typer.Argument(help="Skill names or local directories (default: all)")
    ] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable JSON audit report")
    ] = False,
    compact: Annotated[
        bool, typer.Option("--compact", help="Print only skills with findings plus a summary")
    ] = False,
) -> None:
    """Run static supply-chain and prompt-injection audit on skills."""
    results = _manager().audit(targets or ())
    if as_json:
        payload = [
            {
                "name": name,
                "blocked": report.blocked,
                "has_scripts": report.has_scripts,
                "capabilities": list(report.capabilities),
                "allowed_tools": list(report.allowed_tools),
                "findings": [f._asdict() for f in report.findings],
            }
            for name, report in results
        ]
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        if any(report.blocked for _, report in results):
            raise typer.Exit(1)
        return
    flagged = 0
    blocked = False
    for name, report in results:
        if report.blocked:
            blocked = True
        if report.findings:
            flagged += 1
            codes = ",".join(sorted({f"{f.severity}:{f.code}" for f in report.findings}))
            print(f"{name}\t{codes}")
        elif not compact:
            print(f"{name}\tclean")
    if compact:
        print(f"audited={len(results)} flagged={flagged}")
    if blocked:
        raise typer.Exit(1)


@manage_app.command("bootstrap")
def bootstrap_meta_skill(
    action: Annotated[
        str, typer.Argument(help="Action: install, update, status, or remove")
    ] = "status",
    target: Annotated[
        str,
        typer.Option(
            "--target", help="Target directory: agents, gemini, claude, codex, pi, choco-pi, all"
        ),
    ] = "all",
) -> None:
    """Install, update, inspect or remove the sole skill-lookup meta-skill for agents."""
    manager = _manager()
    if action in {"install", "update"}:
        for directory, outcome in manager.bootstrap_install(__version__, target=target):
            print(f"{outcome}\t{directory}")
    elif action == "status":
        for item in manager.bootstrap_status(__version__, target=target):
            print(f"{item.state}\textra_skills={item.extra_skills}\t{item.target_dir}")
    elif action == "remove":
        for directory, outcome in manager.bootstrap_remove(target=target):
            print(f"{outcome}\t{directory}")
    else:
        raise typer.BadParameter(
            f"Unknown bootstrap action '{action}'. Choose from: install, update, status, remove"
        )


@manage_app.command("profile")
def manage_profiles(
    action: Annotated[str, typer.Argument(help="Action: list, add, or remove")] = "list",
    name: Annotated[str | None, typer.Argument(help="Profile name (for add/remove)")] = None,
    skills_dir: Annotated[
        str | None, typer.Argument(help="Skills directory path (for add)")
    ] = None,
) -> None:
    """Manage agent profiles instead of hardcoding skill directories."""
    manager = _manager()
    if action == "list":
        for profile, resolved in manager.list_profiles():
            state = "enabled" if profile.enabled else "disabled"
            print(f"{profile.name}\t{state}\t{profile.skills_dir}\t{resolved}")
    elif action == "add":
        if not name or not skills_dir:
            raise typer.BadParameter("profile add requires <name> and <skills_dir>")
        profile = manager.add_profile(name, skills_dir)
        print(f"added\t{profile.name}\t{profile.skills_dir}")
    elif action == "remove":
        if not name:
            raise typer.BadParameter("profile remove requires <name>")
        manager.remove_profile(name)
        print(f"removed\t{name}")
    else:
        raise typer.BadParameter(
            f"Unknown profile action '{action}'. Choose from: list, add, remove"
        )


def _print_combined_help() -> None:
    """Print lookup options and management commands in one help screen."""
    for application in (app, manage_app):
        command = get_command(application)
        print(command.get_help(Context(command, info_name="skill-lookup")))


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args in (["-h"], ["--help"]):
        _print_combined_help()
        return 0
    if args and args[0] in {"remember", "recall"}:
        command = memory_app
    elif args and args[0] in _MANAGE_COMMANDS:
        command = manage_app
    else:
        command = app
    try:
        get_command(command).main(args=args, prog_name="skill-lookup")
    except SystemExit as exit_status:
        return exit_status.code if isinstance(exit_status.code, int) else 1
    except (OSError, ValueError, RuntimeError, sqlite3.Error, SecurityBlockError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    raise SystemExit(main())
