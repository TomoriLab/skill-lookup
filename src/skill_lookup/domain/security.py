"""Supply-chain security auditing for skill packages."""

import os
import re
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple
lazy import fnmatch
lazy from urllib.parse import urlparse


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"


class Finding(NamedTuple):
    severity: Severity
    code: str
    path: str
    message: str


class AuditReport(NamedTuple):
    findings: tuple[Finding, ...]
    has_scripts: bool

    @property
    def critical(self) -> tuple[Finding, ...]:
        return tuple(item for item in self.findings if item.severity is Severity.CRITICAL)

    @property
    def high(self) -> tuple[Finding, ...]:
        return tuple(item for item in self.findings if item.severity is Severity.HIGH)

    @property
    def blocked(self) -> bool:
        return bool(self.critical)


# Trojan Source BiDi override/isolate and zero-width characters.
_HIDDEN_UNICODE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\u061c]")

_HIGH_RISK_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "pipe-to-shell",
        re.compile(r"\b(?:curl|wget)\b[^\n|]*\|\s*(?:sh|bash|zsh|dash|python3?)\b", re.IGNORECASE),
        "Downloads and pipes remote content directly into a shell or interpreter",
    ),
    (
        "encoded-exec",
        re.compile(
            r"\b(?:base64\s+(?:-d|--decode)[^\n|]*\|\s*(?:sh|bash|zsh)|powershell[^\n]*-enc(?:odedcommand)?)\b",
            re.IGNORECASE,
        ),
        "Decodes obfuscated payload into a shell",
    ),
)

_SCRIPT_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "credential-access",
        re.compile(
            r"(?:~/|\$HOME/)?(?:\.ssh/|\.aws/|\.gnupg/|\.codex/auth\.json|id_rsa|id_ed25519|/etc/shadow)",
            re.IGNORECASE,
        ),
        "References sensitive credential or private key paths",
    ),
)

_SCRIPT_EXTENSIONS = frozenset({".sh", ".bash", ".zsh", ".py", ".js", ".ts", ".ps1", ".rb", ".pl"})
_TEXT_EXTENSIONS = _SCRIPT_EXTENSIONS | frozenset(
    {".md", ".txt", ".json", ".yaml", ".yml", ".toml"}
)


def validate_source_url(
    source: str, *, trusted_patterns: tuple[str, ...] = (), trust: bool = False
) -> str:
    """Validate source transport security and optional allowlist."""
    cleaned = source.strip()
    if not cleaned:
        raise ValueError("Source URL or path must not be empty")
    if cleaned.startswith("-"):
        raise ValueError(f"Invalid source starting with '-': {cleaned}")

    local = Path(cleaned).expanduser()
    if local.exists():
        return str(local.resolve())

    if cleaned.startswith("http://"):
        raise ValueError(f"Insecure HTTP source rejected (use https:// or ssh://): {cleaned}")

    if cleaned.startswith("git@"):
        host_and_path = cleaned.removeprefix("git@").replace(":", "/", 1)
    else:
        parsed = urlparse(cleaned)
        if parsed.scheme not in {"https", "ssh", "file"}:
            raise ValueError(f"Unsupported source scheme '{parsed.scheme or 'none'}': {cleaned}")
        if parsed.scheme == "file":
            return str(Path(parsed.path).resolve())
        host_and_path = f"{parsed.netloc}{parsed.path}".removesuffix(".git")

    if trusted_patterns and not trust:
        normalized = host_and_path.removesuffix(".git").casefold()
        if not any(fnmatch.fnmatch(normalized, pattern.casefold()) for pattern in trusted_patterns):
            raise ValueError(
                f"Source '{cleaned}' is not in trusted sources. Pass --trust to allow it."
            )
    return cleaned


def audit_skill_directory(root: Path) -> AuditReport:
    """Inspect a staged skill directory for supply-chain and prompt-injection risks."""
    resolved_root = root.resolve(strict=True)
    findings: list[Finding] = []
    has_scripts = False

    for folder, directories, filenames in os.walk(resolved_root, followlinks=False):
        current = Path(folder)
        if ".git" in directories:
            rel_git = (current / ".git").relative_to(resolved_root).as_posix()
            findings.append(
                Finding(
                    Severity.CRITICAL,
                    "git-metadata",
                    rel_git,
                    "Embedded .git directory is not allowed",
                )
            )
            directories.remove(".git")

        for name in list(directories):
            entry = current / name
            if entry.is_symlink():
                rel = entry.relative_to(resolved_root).as_posix()
                target = entry.resolve()
                if not target.is_relative_to(resolved_root):
                    findings.append(
                        Finding(
                            Severity.CRITICAL,
                            "symlink-escape",
                            rel,
                            f"Symlink escapes skill root: {target}",
                        )
                    )

        for name in filenames:
            entry = current / name
            rel = entry.relative_to(resolved_root).as_posix()
            if entry.is_symlink():
                target = entry.resolve()
                if not target.is_relative_to(resolved_root):
                    findings.append(
                        Finding(
                            Severity.CRITICAL,
                            "symlink-escape",
                            rel,
                            f"Symlink escapes skill root: {target}",
                        )
                    )
                continue

            is_script = (
                entry.suffix.lower() in _SCRIPT_EXTENSIONS
                or "scripts" in entry.relative_to(resolved_root).parts
                or bool(entry.stat().st_mode & 0o111)
            )
            if is_script:
                has_scripts = True
                findings.append(
                    Finding(
                        Severity.MEDIUM,
                        "executable-script",
                        rel,
                        "Skill contains executable or script file",
                    )
                )

            if entry.suffix.lower() not in _TEXT_EXTENSIONS and not is_script:
                continue

            try:
                content = entry.read_text(encoding="utf-8")
            except OSError, UnicodeDecodeError:
                continue

            if _HIDDEN_UNICODE_RE.search(content):
                findings.append(
                    Finding(
                        Severity.CRITICAL,
                        "hidden-unicode",
                        rel,
                        "Contains hidden zero-width or BiDi override Unicode characters",
                    )
                )

            for code, pattern, message in _HIGH_RISK_PATTERNS:
                if pattern.search(content):
                    findings.append(Finding(Severity.HIGH, code, rel, message))

            if is_script:
                for code, pattern, message in _SCRIPT_SECRET_PATTERNS:
                    if pattern.search(content):
                        findings.append(Finding(Severity.HIGH, code, rel, message))

    return AuditReport(tuple(findings), has_scripts)
