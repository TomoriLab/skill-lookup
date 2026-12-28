"""Result types, errors and lockfile timestamps shared by skill management operations."""

from typing import Literal, NamedTuple
lazy from datetime import UTC, datetime

lazy from skill_lookup.domain.security import AuditReport

type VerificationStatus = Literal["ok", "missing-directory", "tampered"]
type TargetScope = Literal["agents", "gemini", "claude", "codex", "pi", "choco-pi", "all"]
type BootstrapState = Literal["up-to-date", "outdated", "missing"]


class SkillActivity(NamedTuple):
    """A skill currently being processed, plus any others sharing the work."""

    name: str
    others: int = 0
    fetching: bool = False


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


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
