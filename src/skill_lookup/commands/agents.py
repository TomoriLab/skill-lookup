"""Activation, profile and bootstrap commands for agent directories."""

from typing import Annotated

import typer

from skill_lookup import __version__
from skill_lookup.commands.common import manager as _manager
lazy from skill_lookup.presentation import terminal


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
    terminal.message(f"loaded ({target}): {', '.join(loaded)}")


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
        terminal.message(f"unloaded: {', '.join(unloaded)}")
    else:
        terminal.message("unloaded: none")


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
        terminal.message("active: none")
        return
    terminal.rows(("Skill", "Active directory"), items)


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
        installed = manager.bootstrap_install(__version__, target=target)
        terminal.rows(("Status", "Directory"), ((s, d) for d, s in installed), status=0)
    elif action == "status":
        terminal.rows(
            ("Status", "Other skills", "Directory"),
            (
                (item.state, f"extra_skills={item.extra_skills}", item.target_dir)
                for item in manager.bootstrap_status(__version__, target=target)
            ),
            status=0,
        )
    elif action == "remove":
        removed = manager.bootstrap_remove(target=target)
        terminal.rows(("Status", "Directory"), ((s, d) for d, s in removed), status=0)
    else:
        raise typer.BadParameter(
            f"Unknown bootstrap action '{action}'. Choose from: install, update, status, remove"
        )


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
        terminal.rows(
            ("Profile", "State", "Configured path", "Resolved path"),
            (
                (
                    profile.name,
                    "enabled" if profile.enabled else "disabled",
                    profile.skills_dir,
                    str(resolved),
                )
                for profile, resolved in manager.list_profiles()
            ),
            status=1,
        )
    elif action == "add":
        if not name or not skills_dir:
            raise typer.BadParameter("profile add requires <name> and <skills_dir>")
        profile = manager.add_profile(name, skills_dir)
        terminal.message(f"added\t{profile.name}\t{profile.skills_dir}")
    elif action == "remove":
        if not name:
            raise typer.BadParameter("profile remove requires <name>")
        manager.remove_profile(name)
        terminal.message(f"removed\t{name}")
    else:
        raise typer.BadParameter(
            f"Unknown profile action '{action}'. Choose from: list, add, remove"
        )
