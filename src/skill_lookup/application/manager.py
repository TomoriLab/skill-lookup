"""Skill installation, update, version pinning, verification and remote search."""

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, NamedTuple
lazy import json
lazy import shutil
lazy import tempfile
lazy from collections.abc import Sequence
lazy from concurrent.futures import ThreadPoolExecutor

from skill_lookup.domain.lockfile import LockedSkill, hash_skill_tree
from skill_lookup.domain.metaskill import META_SKILL_NAME, meta_skill_digest, render_meta_skill
from skill_lookup.domain.profiles import AgentProfile
from skill_lookup.domain.security import (
    AuditReport,
    audit_skill_directory,
    hash_and_audit_skill,
    validate_source_url,
)
from skill_lookup.domain.skills import Skill, SkillQuery
from skill_lookup.infrastructure.lockfile import LockfileStore
from skill_lookup.infrastructure.profiles import ProfileStore
lazy from skill_lookup.infrastructure.git import fetch_git_source

type VerificationStatus = Literal["ok", "missing-directory", "tampered"]
type TargetScope = Literal["agents", "gemini", "claude", "codex", "pi", "choco-pi", "all"]
type BootstrapState = Literal["up-to-date", "outdated", "missing"]


class BootstrapStatus(NamedTuple):
    """Meta-skill installation state for a single agent profile directory."""

    target_dir: str
    state: BootstrapState
    extra_skills: int


class SecurityBlockError(ValueError):
    """Raised when a skill fails supply-chain security or rug-pull policy checks."""

    def __init__(self, message: str, report: AuditReport) -> None:
        super().__init__(message)
        self.report = report


class VerificationResult(NamedTuple):
    """Integrity verification outcome comparing disk contents against ``skills.lock.json``."""

    name: str
    ok: bool
    status: VerificationStatus
    modified: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()


class RemoteSkill(NamedTuple):
    """Skill metadata discovered in a remote Git repository or local directory."""

    name: str
    skill_path: str
    description: str


class MigrationReport(NamedTuple):
    """Summary of a legacy ``~/.agents/skills`` migration run."""

    moved: tuple[str, ...]
    imported_lock: tuple[str, ...]
    removed_symlinks: tuple[str, ...]
    skipped: tuple[str, ...]
    dry_run: bool


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _trusted_sources_from_env() -> tuple[str, ...]:
    raw = os.environ.get("SKILL_LOOKUP_TRUSTED_SOURCES", "")
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def _is_git_repo_dir(path: Path) -> bool:
    return (path / ".git").exists()


def _copy_skill_tree(source_dir: Path, destination: Path) -> None:
    shutil.copytree(
        source_dir,
        destination,
        symlinks=True,
        ignore=shutil.ignore_patterns(".git"),
    )


def _stage_humanize_korean(checkout: Path, staged: Path) -> None:
    """Assemble im-not-ai's standalone Codex layout without running its installer."""
    # Git checks out the references link as text. Never resolve a path from that text.
    marker = staged / "references"
    if (
        marker.is_symlink()
        or not marker.is_file()
        or marker.read_bytes() != b"../../../skills/humanize-korean/references"
    ):
        raise ValueError("Unexpected humanize-korean references layout")
    marker.unlink()
    _copy_skill_tree(checkout / "skills/humanize-korean/references", marker)

    # Replace repository-relative launchers and include only install.sh's runtime modules.
    scripts = staged / "scripts"
    if scripts.is_symlink() or not scripts.is_dir():
        raise ValueError("Unexpected humanize-korean scripts layout")
    for filename in (
        "prepare_monolith_input.py",
        "reassemble_chunks.py",
        "verify_change_rate.py",
        "verify_gates.py",
        "restore_modality.py",
        "strip_injected_commas.py",
        "sanitize_text.py",
        "checks.py",
        "console.py",
        "lexical_layer.py",
    ):
        target = scripts / filename
        if target.is_symlink() or target.is_dir():
            raise ValueError(f"Unexpected humanize-korean script target: {filename}")
        shutil.copy2(checkout / "scripts" / filename, target)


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


class SkillManager:
    """Manage skill installation, updates, integrity verification, auditing, and profiles.

    All installations are staged into a temporary directory, audited for supply-chain
    and prompt-injection threats, hashed with SHA-256, and atomically swapped into
    ``store`` before recording provenance in ``skills.lock.json``.
    """

    def __init__(
        self,
        store: Path,
        lockfile_path: Path | None = None,
        *,
        profiles_path: Path | None = None,
        trusted_sources: tuple[str, ...] | None = None,
    ) -> None:
        self.store = store
        self.lockfile_store = LockfileStore(lockfile_path or store.parent / "skills.lock.json")
        self.profile_store = ProfileStore(profiles_path or store.parent / "profiles.json")
        self.trusted_sources = (
            trusted_sources if trusted_sources is not None else _trusted_sources_from_env()
        )

    def install(
        self,
        source: str,
        *,
        skill_path: str | None = None,
        name: str | None = None,
        ref: str | None = None,
        pin: bool = False,
        allow_scripts: bool = False,
        trust: bool = False,
        force: bool = False,
        verify_signature: bool = False,
    ) -> tuple[LockedSkill, AuditReport]:
        validated = validate_source_url(source, trusted_patterns=self.trusted_sources, trust=trust)
        lockfile = self.lockfile_store.load()
        require_signed = verify_signature or os.environ.get("SKILL_LOOKUP_REQUIRE_SIGNED") == "1"

        with tempfile.TemporaryDirectory(prefix="skill-lookup-stage-") as temp_root:
            stage_root = Path(temp_root)
            local_path = Path(validated)
            if local_path.exists() and not _is_git_repo_dir(local_path):
                checkout_dir = local_path
                commit = "local"
                resolved_ref = ref or "local"
            else:
                fetched = fetch_git_source(
                    validated, stage_root / "repo", ref=ref, verify_signature=require_signed
                )
                checkout_dir = fetched.checkout_dir
                commit = fetched.commit
                resolved_ref = fetched.ref

            locked, report = self._install_from_checkout(
                checkout_dir,
                source_url=validated,
                commit=commit,
                resolved_ref=resolved_ref,
                skill_path=skill_path,
                name=name,
                pin=pin,
                allow_scripts=allow_scripts,
                trust=trust,
                force=force,
                existing=lockfile.skills.get(name) if name else None,
                existing_skills=lockfile.skills,
                stage_root=stage_root,
            )
            lockfile.skills[locked.name] = locked
            self.lockfile_store.save(lockfile)
            return locked, report

    def _install_from_checkout(
        self,
        checkout_dir: Path,
        *,
        source_url: str,
        commit: str,
        resolved_ref: str,
        skill_path: str | None,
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
        if (
            source_url.removesuffix(".git") == "https://github.com/epoko77-ai/im-not-ai"
            and rel_skill_path == "codex/skills/humanize-korean"
        ):
            _stage_humanize_korean(checkout_dir, staged_skill)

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

        target_dir = self.store / skill_name
        if target_dir.exists() and not force and existing is None:
            raise ValueError(
                f"Skill directory '{target_dir}' already exists. Pass --force to overwrite."
            )

        _atomic_replace_dir(staged_skill, target_dir)

        now = _utc_now()
        locked = LockedSkill(
            name=skill_name,
            source_url=source_url,
            skill_path=rel_skill_path,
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

    def update(
        self,
        names: Sequence[str] = (),
        *,
        force: bool = False,
        allow_scripts: bool = False,
        trust: bool = False,
    ) -> list[tuple[str, str]]:
        lockfile = self.lockfile_store.load()
        targets = list(names) if names else sorted(lockfile.skills)
        outcomes: dict[str, str] = {}
        grouped: dict[tuple[str, str], list[LockedSkill]] = {}

        for skill_name in targets:
            entry = lockfile.skills.get(skill_name)
            if entry is None:
                raise ValueError(f"Managed skill not found in lockfile: {skill_name}")
            if entry.pinned and not force:
                outcomes[skill_name] = f"skipped (pinned at {entry.commit[:12]})"
                continue
            grouped.setdefault((entry.source_url, entry.ref), []).append(entry)

        changed = False
        for (source_url, ref), entries in grouped.items():
            validated = validate_source_url(
                source_url, trusted_patterns=self.trusted_sources, trust=trust
            )
            with tempfile.TemporaryDirectory(prefix="skill-lookup-update-") as temp_root:
                stage_root = Path(temp_root)
                local_path = Path(validated)
                if local_path.exists() and not _is_git_repo_dir(local_path):
                    checkout_dir = local_path
                    commit = "local"
                    resolved_ref = "local"
                else:
                    fetched = fetch_git_source(
                        validated,
                        stage_root / "repo",
                        ref=None if ref == "local" else ref,
                    )
                    checkout_dir = fetched.checkout_dir
                    commit = fetched.commit
                    resolved_ref = fetched.ref

                for entry in entries:
                    updated, _ = self._install_from_checkout(
                        checkout_dir,
                        source_url=validated,
                        commit=commit,
                        resolved_ref=resolved_ref,
                        skill_path=None if entry.skill_path == "." else entry.skill_path,
                        name=entry.name,
                        pin=entry.pinned,
                        allow_scripts=allow_scripts or entry.has_scripts,
                        trust=trust,
                        force=True,
                        existing=entry,
                        stage_root=stage_root,
                    )
                    lockfile.skills[entry.name] = updated
                    changed = True
                    if updated.tree_sha256 == entry.tree_sha256 and updated.commit == entry.commit:
                        outcomes[entry.name] = f"up-to-date ({updated.commit[:12]})"
                    else:
                        outcomes[entry.name] = (
                            f"updated {entry.commit[:12]} -> {updated.commit[:12]}"
                        )

        if changed:
            self.lockfile_store.save(lockfile)
        return [(skill_name, outcomes[skill_name]) for skill_name in targets]

    def pin(self, name: str, *, ref: str | None = None, unpin: bool = False) -> LockedSkill:
        lockfile = self.lockfile_store.load()
        entry = lockfile.skills.get(name)
        if entry is None:
            raise ValueError(f"Managed skill not found in lockfile: {name}")
        if ref is not None and not unpin:
            updated, _ = self.install(
                entry.source_url,
                skill_path=None if entry.skill_path == "." else entry.skill_path,
                name=entry.name,
                ref=ref,
                pin=True,
                allow_scripts=entry.has_scripts,
                trust=True,
                force=True,
            )
            return updated
        updated = LockedSkill(
            name=entry.name,
            source_url=entry.source_url,
            skill_path=entry.skill_path,
            ref=entry.ref,
            commit=entry.commit,
            pinned=not unpin,
            tree_sha256=entry.tree_sha256,
            files=entry.files,
            installed_at=entry.installed_at,
            updated_at=_utc_now(),
            has_scripts=entry.has_scripts,
        )
        lockfile.skills[name] = updated
        self.lockfile_store.save(lockfile)
        return updated

    def remove(self, name: str) -> None:
        lockfile = self.lockfile_store.load()
        target = self.store / name
        if name not in lockfile.skills and not target.exists():
            raise ValueError(f"Skill not found: {name}")
        if target.exists():
            shutil.rmtree(target)
        if name in lockfile.skills:
            del lockfile.skills[name]
            self.lockfile_store.save(lockfile)

    def list_skills(self) -> list[LockedSkill]:
        lockfile = self.lockfile_store.load()
        return [lockfile.skills[name] for name in sorted(lockfile.skills)]

    def _verify_one(self, entry: LockedSkill) -> VerificationResult:
        target = self.store / entry.name
        if not target.is_dir():
            return VerificationResult(
                entry.name,
                False,
                "missing-directory",
                missing=tuple(sorted(entry.files)),
            )
        current_tree, current_files = hash_skill_tree(target)
        if current_tree == entry.tree_sha256:
            return VerificationResult(entry.name, True, "ok")
        expected_keys = set(entry.files)
        actual_keys = set(current_files)
        missing = tuple(sorted(expected_keys - actual_keys))
        extra = tuple(sorted(actual_keys - expected_keys))
        modified = tuple(
            sorted(k for k in expected_keys & actual_keys if entry.files[k] != current_files[k])
        )
        return VerificationResult(
            entry.name, False, "tampered", modified=modified, missing=missing, extra=extra
        )

    def verify(self, names: Sequence[str] = ()) -> list[VerificationResult]:
        lockfile = self.lockfile_store.load()
        targets = list(names) if names else sorted(lockfile.skills)
        entries: list[LockedSkill] = []
        for skill_name in targets:
            entry = lockfile.skills.get(skill_name)
            if entry is None:
                raise ValueError(f"Managed skill not found in lockfile: {skill_name}")
            entries.append(entry)
        if len(entries) <= 1:
            return [self._verify_one(entry) for entry in entries]
        workers = min(8, os.cpu_count() or 4, len(entries))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(self._verify_one, entries))

    def search_source(
        self, source: str, query: str = "", *, ref: str | None = None, trust: bool = False
    ) -> list[RemoteSkill]:
        validated = validate_source_url(source, trusted_patterns=self.trusted_sources, trust=trust)
        with tempfile.TemporaryDirectory(prefix="skill-lookup-search-") as temp_root:
            local_path = Path(validated)
            if local_path.exists() and not _is_git_repo_dir(local_path):
                checkout_dir = local_path
            else:
                fetched = fetch_git_source(validated, Path(temp_root) / "repo", ref=ref)
                checkout_dir = fetched.checkout_dir

            skills: list[Skill] = []
            rel_map: dict[str, str] = {}
            for skill_md in sorted(checkout_dir.rglob("SKILL.md")):
                if ".git" in skill_md.parts:
                    continue
                with skill_md.open("r", encoding="utf-8", errors="replace") as stream:
                    skill = Skill.from_lines(skill_md, stream)
                skills.append(skill)
                rel_map[skill.location] = skill_md.parent.relative_to(checkout_dir).as_posix()

            selected = SkillQuery(query).select(skills, limit=50) if query.strip() else skills

            return [
                RemoteSkill(skill.name, rel_map[skill.location], skill.description)
                for skill in selected
            ]

    def migrate(
        self,
        *,
        home: Path | None = None,
        agents_dir: Path | None = None,
        clean_symlinks: bool = True,
        dry_run: bool = False,
    ) -> MigrationReport:
        """Migrate legacy ~/.agents/skills and agent symlinks into the skill-lookup store."""
        base_home = home if home is not None else Path.home()
        legacy_root = agents_dir if agents_dir is not None else base_home / ".agents"
        legacy_skills = legacy_root / "skills"
        legacy_lock_path = legacy_root / ".skill-lock.json"

        legacy_meta: dict[str, dict[str, str]] = {}
        if legacy_lock_path.is_file():
            try:
                raw = json.loads(legacy_lock_path.read_text(encoding="utf-8"))
                raw_skills = raw.get("skills", {})
                if isinstance(raw_skills, dict):
                    legacy_meta = {str(k): v for k, v in raw_skills.items() if isinstance(v, dict)}
            except OSError, ValueError:
                legacy_meta = {}

        moved: list[str] = []
        skipped: list[str] = []
        if legacy_skills.is_dir():
            if not dry_run:
                self.store.mkdir(parents=True, exist_ok=True)
            for entry in sorted(legacy_skills.iterdir()):
                if entry.name.startswith(".") or not entry.is_dir() or entry.is_symlink():
                    continue
                target = self.store / entry.name
                if target.exists():
                    skipped.append(entry.name)
                    continue
                if not dry_run:
                    shutil.move(str(entry), str(target))
                moved.append(entry.name)

        removed_symlinks: list[str] = []
        if clean_symlinks:
            legacy_resolved = legacy_skills.resolve() if legacy_skills.exists() else legacy_skills
            for directory in self._target_dirs("all", base_home):
                if not directory.is_dir() or directory.resolve() == legacy_resolved:
                    continue
                for entry in sorted(directory.iterdir()):
                    if entry.is_symlink():
                        if not dry_run:
                            entry.unlink()
                        removed_symlinks.append(str(entry))

        lockfile = self.lockfile_store.load()
        imported_lock: list[str] = []
        now = _utc_now()
        to_import: list[Path] = []
        if self.store.is_dir():
            for entry in sorted(self.store.iterdir()):
                if entry.name.startswith(".") or not entry.is_dir() or entry.is_symlink():
                    continue
                if entry.name in lockfile.skills or not (entry / "SKILL.md").is_file():
                    continue
                imported_lock.append(entry.name)
                if not dry_run:
                    to_import.append(entry)

        if not dry_run and to_import:

            def _build_entry(entry: Path) -> LockedSkill | None:
                try:
                    tree_sha256, files, report = hash_and_audit_skill(entry)
                except OSError, ValueError:
                    return None
                meta = legacy_meta.get(entry.name, {})
                raw_skill_path = str(meta.get("skillPath", "."))
                if raw_skill_path.endswith("/SKILL.md"):
                    raw_skill_path = raw_skill_path.removesuffix("/SKILL.md")
                elif raw_skill_path == "SKILL.md":
                    raw_skill_path = "."
                return LockedSkill(
                    name=entry.name,
                    source_url=str(meta.get("sourceUrl") or str(entry)),
                    skill_path=raw_skill_path or ".",
                    ref=str(meta.get("ref") or ("main" if meta.get("sourceUrl") else "local")),
                    commit=str(meta.get("commit") or "local"),
                    pinned=False,
                    tree_sha256=tree_sha256,
                    files=files,
                    installed_at=str(meta.get("installedAt") or now),
                    updated_at=str(meta.get("updatedAt") or now),
                    has_scripts=report.has_scripts,
                    capabilities=report.capabilities,
                    allowed_tools=report.allowed_tools,
                    description_sha256=report.description_sha256,
                )

            workers = min(8, os.cpu_count() or 4, len(to_import))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for built in pool.map(_build_entry, to_import):
                    if built is not None:
                        lockfile.skills[built.name] = built
            self.lockfile_store.save(lockfile)

        return MigrationReport(
            moved=tuple(moved),
            imported_lock=tuple(imported_lock),
            removed_symlinks=tuple(removed_symlinks),
            skipped=tuple(skipped),
            dry_run=dry_run,
        )

    def _target_dirs(self, target: str, home: Path) -> tuple[Path, ...]:
        return self.profile_store.load().resolve_dirs(target, home=home)

    def list_profiles(self, *, home: Path | None = None) -> list[tuple[AgentProfile, Path]]:
        base_home = home if home is not None else Path.home()
        registry = self.profile_store.load()
        return [
            (profile, profile.resolved_dir(home=base_home))
            for _, profile in sorted(registry.profiles.items())
        ]

    def add_profile(self, name: str, skills_dir: str, *, enabled: bool = True) -> AgentProfile:
        cleaned = name.strip()
        if not cleaned or cleaned == "all":
            raise ValueError(f"Invalid profile name: {name}")
        registry = self.profile_store.load()
        profile = AgentProfile(name=cleaned, skills_dir=skills_dir.strip(), enabled=enabled)
        registry.profiles[cleaned] = profile
        self.profile_store.save(registry)
        return profile

    def remove_profile(self, name: str) -> None:
        registry = self.profile_store.load()
        if name not in registry.profiles:
            raise ValueError(f"Profile not found: {name}")
        del registry.profiles[name]
        self.profile_store.save(registry)

    def load_skills(
        self,
        names: Sequence[str],
        *,
        target: str = "agents",
        home: Path | None = None,
        verify: bool = True,
    ) -> list[str]:
        """Activate (symlink) selected skills from the store into an agent directory."""
        if not names:
            raise ValueError("Provide at least one skill name to load")
        base_home = home if home is not None else Path.home()
        lockfile = self.lockfile_store.load()
        target_dirs = self._target_dirs(target, base_home)
        loaded: list[str] = []
        for skill_name in names:
            source = self.store / skill_name
            if not (source / "SKILL.md").is_file():
                raise ValueError(f"Skill not found in store: {skill_name}")
            if verify and skill_name in lockfile.skills:
                result = self._verify_one(lockfile.skills[skill_name])
                if not result.ok:
                    raise ValueError(
                        f"Refusing to load tampered skill '{skill_name}' ({result.status})"
                    )
            for directory in target_dirs:
                directory.mkdir(parents=True, exist_ok=True)
                link = directory / skill_name
                if link.is_symlink():
                    if link.resolve() == source.resolve():
                        continue
                    link.unlink()
                elif link.exists():
                    raise ValueError(f"Non-symlink already exists at {link}")
                link.symlink_to(source)
            loaded.append(skill_name)
        return loaded

    def unload_skills(
        self,
        names: Sequence[str] = (),
        *,
        unload_all: bool = False,
        target: str = "all",
        home: Path | None = None,
    ) -> list[str]:
        """Deactivate (remove symlinks for) loaded skills without touching the store."""
        if not names and not unload_all:
            raise ValueError("Provide skill names or --all to unload")
        base_home = home if home is not None else Path.home()
        resolved_store = self.store.resolve()
        target_dirs = self._target_dirs(target, base_home)
        unloaded: list[str] = []
        requested = set(names)
        for directory in target_dirs:
            if not directory.is_dir():
                continue
            for entry in sorted(directory.iterdir()):
                if not entry.is_symlink():
                    continue
                if not unload_all and entry.name not in requested:
                    continue
                if entry.resolve().is_relative_to(resolved_store):
                    entry.unlink()
                    if entry.name not in unloaded:
                        unloaded.append(entry.name)
        return unloaded

    def audit(self, targets: Sequence[str] = ()) -> list[tuple[str, AuditReport]]:
        """Run supply-chain security audit on installed skills or local directories."""
        items: list[tuple[str, Path]] = []
        if targets:
            for item in targets:
                local = Path(item).expanduser()
                if local.is_dir():
                    items.append((local.name, local))
                else:
                    candidate = self.store / item
                    if not candidate.is_dir():
                        raise ValueError(f"Skill or directory not found: {item}")
                    items.append((item, candidate))
        elif self.store.is_dir():
            for entry in sorted(self.store.iterdir()):
                if (
                    entry.is_dir()
                    and not entry.name.startswith(".")
                    and (entry / "SKILL.md").is_file()
                ):
                    items.append((entry.name, entry))

        def _audit_one(pair: tuple[str, Path]) -> tuple[str, AuditReport]:
            return pair[0], audit_skill_directory(pair[1])

        if len(items) <= 1:
            return [_audit_one(pair) for pair in items]
        workers = min(8, os.cpu_count() or 4, len(items))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(_audit_one, items))

    def active_skills(
        self, *, target: str = "all", home: Path | None = None
    ) -> list[tuple[str, str]]:
        """List currently loaded (symlinked) skills in target agent directories."""
        base_home = home if home is not None else Path.home()
        resolved_store = self.store.resolve()
        target_dirs = self._target_dirs(target, base_home)
        active: list[tuple[str, str]] = []
        for directory in target_dirs:
            if not directory.is_dir():
                continue
            for entry in sorted(directory.iterdir()):
                if entry.is_symlink() and entry.resolve().is_relative_to(resolved_store):
                    active.append((entry.name, str(directory)))
        return active

    def bootstrap_install(
        self,
        version: str,
        *,
        target: str = "all",
        home: Path | None = None,
    ) -> list[tuple[str, str]]:
        """Install or update the canonical skill-lookup meta-skill in target agent directories."""
        base_home = home if home is not None else Path.home()
        content = render_meta_skill(version)
        expected_digest = meta_skill_digest(version)
        results: list[tuple[str, str]] = []
        for directory in self._target_dirs(target, base_home):
            skill_file = directory / META_SKILL_NAME / "SKILL.md"
            if skill_file.is_file():
                current = skill_file.read_text(encoding="utf-8", errors="replace")
                import hashlib

                if hashlib.sha256(current.encode("utf-8")).hexdigest() == expected_digest:
                    results.append((str(directory), "up-to-date"))
                    continue
                action = "updated"
            else:
                action = "installed"
            skill_file.parent.mkdir(parents=True, exist_ok=True)
            skill_file.write_text(content, encoding="utf-8")
            results.append((str(directory), action))
        return results

    def bootstrap_status(
        self,
        version: str,
        *,
        target: str = "all",
        home: Path | None = None,
    ) -> list[BootstrapStatus]:
        """Report meta-skill status and count of non-meta skills in each agent directory."""
        import hashlib

        base_home = home if home is not None else Path.home()
        expected_digest = meta_skill_digest(version)
        statuses: list[BootstrapStatus] = []
        for directory in self._target_dirs(target, base_home):
            skill_file = directory / META_SKILL_NAME / "SKILL.md"
            extra = 0
            if directory.is_dir():
                for entry in directory.iterdir():
                    if entry.name.startswith(".") or entry.name == META_SKILL_NAME:
                        continue
                    if entry.is_dir() or entry.is_symlink():
                        extra += 1
            if not skill_file.is_file():
                state: BootstrapState = "missing"
            else:
                current = skill_file.read_text(encoding="utf-8", errors="replace")
                digest = hashlib.sha256(current.encode("utf-8")).hexdigest()
                state = "up-to-date" if digest == expected_digest else "outdated"
            statuses.append(BootstrapStatus(str(directory), state, extra))
        return statuses

    def bootstrap_remove(
        self,
        *,
        target: str = "all",
        home: Path | None = None,
    ) -> list[tuple[str, str]]:
        """Remove the managed skill-lookup meta-skill from target agent directories."""
        base_home = home if home is not None else Path.home()
        results: list[tuple[str, str]] = []
        for directory in self._target_dirs(target, base_home):
            skill_dir = directory / META_SKILL_NAME
            if skill_dir.exists():
                shutil.rmtree(skill_dir)
                results.append((str(directory), "removed"))
            else:
                results.append((str(directory), "not-installed"))
        return results
