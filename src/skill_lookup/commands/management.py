"""Manage, verify and audit skills in the local store."""

import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated
lazy import json

import typer

from skill_lookup.commands import agents
from skill_lookup.commands.common import application
from skill_lookup.commands.common import manager as _manager
lazy from skill_lookup.application.manager import SkillManager
lazy from skill_lookup.domain.documents import grapheme_slice
lazy from skill_lookup.infrastructure import skill_store
lazy from skill_lookup.presentation import terminal
lazy from skill_lookup.presentation.progress import track_batch

manage_app = application()
ProgressOption = Annotated[
    bool | None,
    typer.Option(
        "--progress/--no-progress",
        help="Show progress and the current skill on stderr. Defaults to interactive batches.",
    ),
]


@contextmanager
def _batch_manager(
    label: str, progress: bool | None, *, quiet: bool = False
) -> Generator[SkillManager]:
    with track_batch(label, progress, quiet=quiet) as (report, describe):
        yield SkillManager(skill_store(), progress=report, activity=describe)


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
    terminal.message(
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
    progress: ProgressOption = None,
) -> None:
    """Update managed skills from their recorded sources."""
    with _batch_manager("Updating", progress) as manager:
        outcomes = manager.update(
            names or (), force=force, allow_scripts=allow_scripts, trust=trust
        )
    terminal.rows(("Skill", "Update"), outcomes, status=1)


@manage_app.command("remove")
def remove_skill(
    name: Annotated[str, typer.Argument(help="Installed skill name to remove")],
) -> None:
    """Remove an installed skill and its lockfile entry."""
    _manager().remove(name)
    terminal.message(f"removed {name}")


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
    terminal.rows(
        ("Skill", "Ref", "Commit", "Version", "Digest"),
        (
            (
                item.name,
                item.ref,
                item.commit[:12],
                "pinned" if item.pinned else "floating",
                f"sha256:{item.tree_sha256[:12]}",
            )
            for item in items
        ),
        status=3,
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
    progress: ProgressOption = None,
) -> None:
    """Verify installed skills against recorded SHA-256 digests."""
    with _batch_manager("Verifying", progress, quiet=compact) as manager:
        results = manager.verify(names or ())
    records: list[tuple[str, ...]] = []
    passed = 0
    for item in results:
        if item.ok:
            passed += 1
            if not compact:
                records.append((item.name, "ok"))
        else:
            details = []
            if item.modified:
                details.append(f"modified={','.join(item.modified)}")
            if item.missing:
                details.append(f"missing={','.join(item.missing)}")
            if item.extra:
                details.append(f"extra={','.join(item.extra)}")
            records.append(
                (item.name, item.status, " ".join(details)) if details else (item.name, item.status)
            )
    columns = ("Skill", "Integrity", "Details") if passed < len(results) else ("Skill", "Integrity")
    terminal.rows(columns, records, status=1, compact=compact)
    if compact:
        print(f"{passed}/{len(results)} ok")
    if passed < len(results):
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
    terminal.rows(
        ("Skill", "Version", "Ref", "Commit"),
        [(updated.name, state, updated.ref, updated.commit[:12])],
        status=1,
    )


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
    records = []
    for item in _manager().search_source(source, query, ref=ref, trust=trust)[:limit]:
        desc = item.description
        if compact and len(desc) > 80:
            desc = grapheme_slice(desc, 0, 77).rstrip() + "..."
        records.append((item.name, item.skill_path, desc))
    terminal.rows(("Skill", "Path", "Description"), records, compact=compact)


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
    progress: ProgressOption = None,
) -> None:
    """Migrate legacy ~/.agents/skills and symlinks into the skill-lookup store."""
    with _batch_manager("Importing", progress) as manager:
        report = manager.migrate(
            agents_dir=agents_dir, clean_symlinks=clean_symlinks, dry_run=dry_run
        )
    prefix = "[dry-run] " if report.dry_run else ""
    terminal.message(
        f"{prefix}moved={len(report.moved)} locked={len(report.imported_lock)} "
        f"removed_symlinks={len(report.removed_symlinks)} skipped={len(report.skipped)}"
    )


manage_app.command("load")(agents.load_skills_cmd)
manage_app.command("unload")(agents.unload_skills_cmd)
manage_app.command("active")(agents.active_skills_cmd)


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
    progress: ProgressOption = None,
) -> None:
    """Run static supply-chain and prompt-injection audit on skills."""
    with _batch_manager("Auditing", progress, quiet=compact or as_json) as manager:
        results = manager.audit(targets or ())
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
    records = []
    for name, report in results:
        if report.blocked:
            blocked = True
        if report.findings:
            flagged += 1
            codes = ",".join(sorted({f"{f.severity}:{f.code}" for f in report.findings}))
            records.append((name, codes))
        elif not compact:
            records.append((name, "clean"))
    terminal.rows(("Skill", "Audit"), records, status=1, compact=compact)
    if compact:
        print(f"audited={len(results)} flagged={flagged}")
    if blocked:
        raise typer.Exit(1)


manage_app.command("bootstrap")(agents.bootstrap_meta_skill)
manage_app.command("profile")(agents.manage_profiles)
