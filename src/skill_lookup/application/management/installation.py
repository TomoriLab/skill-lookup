"""Stage and audit a skill from a checkout before replacing the installed tree."""

import os
from pathlib import Path
lazy import shutil

from skill_lookup.application.management import SecurityBlockError, utc_now
from skill_lookup.domain.lockfile import LockedSkill
lazy from skill_lookup.domain.security import AuditReport, hash_and_audit_skill
lazy from skill_lookup.domain.skills import Skill
lazy from skill_lookup.infrastructure.includes import stage_includes


def _copy_skill_tree(source_dir: Path, destination: Path) -> None:
    shutil.copytree(
        source_dir,
        destination,
        symlinks=True,
        ignore=shutil.ignore_patterns(".git"),
    )


def _locate_skill_dir(checkout_dir: Path, skill_path: str | None) -> tuple[Path, str]:
    if skill_path:
        cleaned = skill_path.strip().strip("/")
        candidate = (checkout_dir / cleaned).resolve()
        if not candidate.is_relative_to(checkout_dir.resolve()):
            raise ValueError(f"Skill path escapes repository root: {skill_path}")
        if candidate.is_file() and candidate.name == "SKILL.md":
            candidate = candidate.parent
        if not (candidate / "SKILL.md").is_file():
            raise ValueError(f"No SKILL.md found at '{skill_path}'")
        rel = candidate.relative_to(checkout_dir.resolve()).as_posix()
        return candidate, rel

    if (checkout_dir / "SKILL.md").is_file():
        return checkout_dir, "."

    found = sorted(checkout_dir.rglob("SKILL.md"))
    found = [p for p in found if ".git" not in p.parts]
    if len(found) == 1:
        parent = found[0].parent
        return parent, parent.relative_to(checkout_dir).as_posix()
    if not found:
        raise ValueError("No SKILL.md found in source")
    choices = ", ".join(p.parent.relative_to(checkout_dir).as_posix() for p in found[:5])
    raise ValueError(
        f"Multiple skills found ({len(found)}). Specify --path (e.g. {choices}) "
        "or use 'skill-lookup search'."
    )


def _read_skill_name(skill_dir: Path, fallback: str) -> str:
    skill_md = skill_dir / "SKILL.md"
    with skill_md.open("r", encoding="utf-8", errors="replace") as stream:
        skill = Skill.from_lines(skill_md, stream)
    return skill.name.strip() or fallback


def _enforce_audit(report: AuditReport, *, allow_scripts: bool, trust: bool) -> None:
    if report.blocked:
        details = "; ".join(f"[{f.code}] {f.path}: {f.message}" for f in report.critical)
        raise SecurityBlockError(f"Blocked by critical security findings: {details}", report)
    if report.high and not trust:
        details = "; ".join(f"[{f.code}] {f.path}: {f.message}" for f in report.high)
        raise SecurityBlockError(
            f"Blocked by high-risk findings (pass --trust to override): {details}", report
        )
    if report.has_scripts and not allow_scripts:
        raise SecurityBlockError(
            "Skill contains executable scripts. Pass --allow-scripts to allow installation.",
            report,
        )


def _atomic_replace_dir(staged: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = target.parent / f".{target.name}.backup-{os.getpid()}"
    if backup.exists():
        shutil.rmtree(backup)
    had_existing = target.exists()
    if had_existing:
        os.replace(target, backup)
    try:
        shutil.move(str(staged), str(target))
    except Exception:
        if had_existing and backup.exists() and not target.exists():
            os.replace(backup, target)
        raise
    else:
        if backup.exists():
            shutil.rmtree(backup)


def install_from_checkout(
    store: Path,
    checkout_dir: Path,
    *,
    source_url: str,
    commit: str,
    resolved_ref: str,
    skill_path: str | None,
    includes: tuple[str, ...],
    name: str | None,
    pin: bool,
    allow_scripts: bool,
    trust: bool,
    force: bool,
    existing: LockedSkill | None,
    stage_root: Path,
    existing_skills: dict[str, LockedSkill] | None = None,
) -> tuple[LockedSkill, AuditReport]:
    src_skill_dir, rel_skill_path = _locate_skill_dir(checkout_dir, skill_path)
    staged_skill = stage_root / f"skill-{os.getpid()}-{id(src_skill_dir)}"
    _copy_skill_tree(src_skill_dir, staged_skill)
    stage_includes(checkout_dir, staged_skill, includes)

    tree_sha256, files, report = hash_and_audit_skill(staged_skill)
    _enforce_audit(report, allow_scripts=allow_scripts, trust=trust)

    skill_name = name or _read_skill_name(staged_skill, src_skill_dir.name)
    if "/" in skill_name or "\\" in skill_name or skill_name in {".", ".."}:
        raise ValueError(f"Invalid skill name: {skill_name}")

    if existing is None and existing_skills is not None:
        existing = existing_skills.get(skill_name)

    if existing is not None and not trust:
        added_caps = sorted(set(report.capabilities) - set(existing.capabilities))
        added_tools = sorted(set(report.allowed_tools) - set(existing.allowed_tools))
        if added_caps or added_tools:
            diff_parts = [f"+cap:{c}" for c in added_caps] + [f"+tool:{t}" for t in added_tools]
            raise SecurityBlockError(
                f"Capability escalation (potential rug pull) detected on '{existing.name}': "
                f"{', '.join(diff_parts)}. Pass --trust to approve.",
                report,
            )

    target_dir = store / skill_name
    if target_dir.exists() and not force and existing is None:
        raise ValueError(
            f"Skill directory '{target_dir}' already exists. Pass --force to overwrite."
        )

    _atomic_replace_dir(staged_skill, target_dir)

    now = utc_now()
    locked = LockedSkill(
        name=skill_name,
        source_url=source_url,
        skill_path=rel_skill_path,
        includes=includes,
        ref=resolved_ref,
        commit=commit,
        pinned=pin,
        tree_sha256=tree_sha256,
        files=files,
        installed_at=existing.installed_at if existing else now,
        updated_at=now,
        has_scripts=report.has_scripts,
        capabilities=report.capabilities,
        allowed_tools=report.allowed_tools,
        description_sha256=report.description_sha256,
    )
    return locked, report
