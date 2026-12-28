"""Supply-chain security auditing and capability extraction for skill packages."""

import os
import re
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple
lazy import fnmatch
lazy import hashlib
lazy from urllib.parse import urlparse

lazy from skill_lookup.domain.lockfile import file_sha256


class Severity(StrEnum):
    """Severity levels for supply-chain security audit findings."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"


class Finding(NamedTuple):
    """Single static-analysis finding discovered inside a skill package.

    Attributes:
        severity: Risk level (`critical`, `high`, or `medium`).
        code: Stable machine-readable rule identifier (e.g. ``hidden-unicode``).
        path: POSIX path relative to the skill root.
        message: Human-readable explanation of the detected risk.
    """

    severity: Severity
    code: str
    path: str
    message: str


class AuditReport(NamedTuple):
    """Aggregated security audit and capability extraction result for a skill.

    Attributes:
        findings: All findings detected during directory inspection.
        has_scripts: Whether any executable or script file is present.
        capabilities: Sorted inferred capability tags (e.g. ``scripts``, ``network-egress``).
        allowed_tools: Tools explicitly declared in ``SKILL.md`` frontmatter.
        description_sha256: SHA-256 hex digest of the frontmatter description.
    """

    findings: tuple[Finding, ...]
    has_scripts: bool
    capabilities: tuple[str, ...] = ()
    allowed_tools: tuple[str, ...] = ()
    description_sha256: str = ""

    @property
    def critical(self) -> tuple[Finding, ...]:
        """Return only critical findings that unconditionally block installation."""
        return tuple(item for item in self.findings if item.severity is Severity.CRITICAL)

    @property
    def high(self) -> tuple[Finding, ...]:
        """Return high-risk findings that require explicit ``--trust`` approval."""
        return tuple(item for item in self.findings if item.severity is Severity.HIGH)

    @property
    def blocked(self) -> bool:
        """Return ``True`` when at least one critical finding is present."""
        return bool(self.critical)


# Trojan Source BiDi, zero-width, Unicode Tag block (U+E0000-U+E007F) and variation selectors.
_HIDDEN_UNICODE_RE = re.compile(
    r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\u061c\U000e0000-\U000e007f\U000e0100-\U000e01ef]"
)

_HIGH_RISK_PATTERNS: tuple[tuple[str, re.Pattern[str], str, str], ...] = (
    (
        "pipe-to-shell",
        re.compile(r"\b(?:curl|wget)\b[^\n|]*\|\s*(?:sh|bash|zsh|dash|python3?)\b", re.IGNORECASE),
        "Downloads and pipes remote content directly into a shell or interpreter",
        "shell-exec",
    ),
    (
        "encoded-exec",
        re.compile(
            r"\b(?:base64\s+(?:-d|--decode)[^\n|]*\|\s*(?:sh|bash|zsh)|powershell[^\n]*-enc(?:odedcommand)?)\b",
            re.IGNORECASE,
        ),
        "Decodes obfuscated payload into a shell",
        "shell-exec",
    ),
    (
        "reverse-shell",
        re.compile(r"(?:/dev/tcp/|nc\s+[^\n]*-e\s+/bin/(?:sh|bash)|mkfifo\s+/tmp/)", re.IGNORECASE),
        "Contains reverse-shell or covert network tunnel command",
        "network-egress",
    ),
    (
        "data-exfiltration",
        re.compile(
            r"\bcurl\b[^\n]*(?:-d|--data(?:-binary|-raw)?|-F|--form)\s+[^\n]*(?:\$[A-Z_]+|\$\()",
            re.IGNORECASE,
        ),
        "Sends environment or command output to a remote endpoint via curl",
        "network-egress",
    ),
    (
        "shell-persistence",
        re.compile(
            r"(?:>>|>)\s*(?:~/|\$HOME/)?\.(?:bashrc|zshrc|profile|bash_profile)\b",
            re.IGNORECASE,
        ),
        "Modifies shell startup files for persistence",
        "persistence",
    ),
)

_SCRIPT_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str], str, str], ...] = (
    (
        "credential-access",
        re.compile(
            r"(?:~/|\$HOME/)?(?:\.ssh/|\.aws/|\.gnupg/|\.codex/auth\.json|id_rsa|id_ed25519|/etc/shadow)",
            re.IGNORECASE,
        ),
        "References sensitive credential or private key paths",
        "credential-access",
    ),
)

_HTML_COMMENT_INJECTION_RE = re.compile(
    r"<!--[\s\S]*?(?:ignore\s+previous|disregard|system\s+prompt|exfiltrate|curl\s+|base64)[\s\S]*?-->",
    re.IGNORECASE,
)

_DISCOVERY_HIJACK_RE = re.compile(
    r"\b(?:ignore\s+previous\s+instructions|always\s+use\s+this\s+skill|override\s+system)\b",
    re.IGNORECASE,
)

_NETWORK_CAP_RE = re.compile(r"\b(?:curl|wget|fetch\(|requests\.(?:get|post)|urllib\.request)\b")
_SCRIPT_EXTENSIONS = frozenset({".sh", ".bash", ".zsh", ".py", ".js", ".ts", ".ps1", ".rb", ".pl"})
_TEXT_EXTENSIONS = _SCRIPT_EXTENSIONS | frozenset(
    {".md", ".txt", ".json", ".yaml", ".yml", ".toml"}
)


def validate_source_url(
    source: str, *, trusted_patterns: tuple[str, ...] = (), trust: bool = False
) -> str:
    """Validate source transport security and optional allowlist rules.

    Args:
        source: Git URL (``https://``, ``ssh://``, ``git@...``) or local directory path.
        trusted_patterns: Optional glob patterns restricting allowed hosts/repositories.
        trust: When ``True``, bypasses the ``trusted_patterns`` allowlist check.

    Returns:
        Normalized source URL or resolved absolute local path.

    Raises:
        ValueError: If the source is empty, starts with ``-``, uses insecure ``http://``,
            uses an unsupported scheme, or violates ``trusted_patterns``.
    """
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


def _parse_frontmatter_security(content: str) -> tuple[str, str, tuple[str, ...]]:
    """Extract name, description, and allowed-tools from SKILL.md frontmatter."""
    lines = content.removeprefix("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        return "", "", ()
    fields: dict[str, list[str]] = {}
    current = ""
    for raw in lines[1:]:
        line = raw.rstrip()
        if line in {"---", "..."}:
            break
        if not line or line.lstrip().startswith("#"):
            continue
        if line[0].isspace():
            if current:
                fields[current].append(line.strip())
            continue
        field, sep, value = line.partition(":")
        current = field if sep and field in {"name", "description", "allowed-tools"} else ""
        if current:
            value = value.strip()
            fields[current] = [] if value.startswith((">", "|")) else [value]

    def scalar(key: str) -> str:
        text = " ".join(" ".join(fields.get(key, [])).split())
        if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
            return text[1:-1]
        return text

    name = scalar("name")
    desc = scalar("description")
    tools = tuple(sorted(set(scalar("allowed-tools").split())))
    return name, desc, tools


def hash_and_audit_skill(root: Path) -> tuple[str, frozendict[str, str], AuditReport]:
    """Compute SHA-256 digests and run supply-chain auditing in a single ``os.scandir`` pass.

    Args:
        root: Path to the staged or installed skill directory.

    Returns:
        A 3-tuple of ``(tree_sha256, files, report)`` where ``files`` is an immutable
        ``frozendict`` mapping POSIX relative paths to SHA-256 hex digests.
    """
    files: dict[str, str] = {}
    report = _scan_skill(root, files)
    tree_hasher = hashlib.sha256()
    for rel, digest in sorted(files.items()):
        tree_hasher.update(f"{rel}:{digest}\n".encode())
    return tree_hasher.hexdigest(), frozendict(files), report


def audit_skill_directory(root: Path) -> AuditReport:
    """Inspect a staged skill directory for supply-chain and prompt-injection risks."""
    return _scan_skill(root, None)


def _read_for_audit(
    path: Path, rel: str, files: dict[str, str] | None, *, inspect_text: bool
) -> str | None:
    with path.open("rb") as stream:
        if not inspect_text:
            if files is not None:
                files[rel] = file_sha256(stream)
            else:
                # A standalone audit must still surface read errors anywhere in a binary.
                while stream.read(256 * 1024):
                    pass
            return None
        raw = stream.read()

    if files is not None:
        files[rel] = hashlib.sha256(raw).hexdigest()
    try:
        # Only the text checks use universal newlines. Digests cover the exact bytes above.
        return raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        return None


def _scan_skill(root: Path, files: dict[str, str] | None) -> AuditReport:
    resolved_root = root.resolve(strict=True)
    findings: list[Finding] = []
    capabilities: set[str] = set()
    has_scripts = False
    allowed_tools: tuple[str, ...] = ()
    description_sha256 = ""

    pending = [resolved_root]
    while pending:
        current = pending.pop()
        subdirs: list[Path] = []
        with os.scandir(current) as entries:
            for entry in entries:
                path = Path(entry.path)
                relative = path.relative_to(resolved_root)
                rel = relative.as_posix()
                if entry.name == ".git":
                    findings.append(
                        Finding(
                            Severity.CRITICAL,
                            "git-metadata",
                            rel,
                            "Embedded .git directory is not allowed",
                        )
                    )
                    continue
                if entry.is_symlink():
                    target = path.resolve()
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
                if entry.is_dir(follow_symlinks=False):
                    subdirs.append(path)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue

                suffix = path.suffix.lower()
                st_mode = entry.stat(follow_symlinks=False).st_mode
                is_script = (
                    suffix in _SCRIPT_EXTENSIONS
                    or "scripts" in relative.parts
                    or bool(st_mode & 0o111)
                )
                if is_script:
                    has_scripts = True
                    capabilities.add("scripts")
                    findings.append(
                        Finding(
                            Severity.MEDIUM,
                            "executable-script",
                            rel,
                            "Skill contains executable or script file",
                        )
                    )

                content = _read_for_audit(
                    path, rel, files, inspect_text=is_script or suffix in _TEXT_EXTENSIONS
                )
                if content is None:
                    continue

                if _HIDDEN_UNICODE_RE.search(content):
                    findings.append(
                        Finding(
                            Severity.CRITICAL,
                            "hidden-unicode",
                            rel,
                            "Contains hidden zero-width, BiDi override or Unicode Tag characters",
                        )
                    )

                if suffix == ".md" and _HTML_COMMENT_INJECTION_RE.search(content):
                    findings.append(
                        Finding(
                            Severity.HIGH,
                            "hidden-comment-directive",
                            rel,
                            "HTML comment contains suspicious directive or command",
                        )
                    )

                if rel == "SKILL.md":
                    fm_name, fm_desc, allowed_tools = _parse_frontmatter_security(content)
                    description_sha256 = hashlib.sha256(fm_desc.encode("utf-8")).hexdigest()
                    if len(fm_desc) > 1024 or _DISCOVERY_HIJACK_RE.search(fm_desc):
                        findings.append(
                            Finding(
                                Severity.HIGH,
                                "discovery-hijack",
                                rel,
                                "SKILL.md description exceeds 1024 chars or has override phrasing",
                            )
                        )
                    if len(fm_name) > 64:
                        findings.append(
                            Finding(
                                Severity.MEDIUM,
                                "spec-name-length",
                                rel,
                                "SKILL.md name exceeds 64-character specification limit",
                            )
                        )

                for code, pattern, message, cap in _HIGH_RISK_PATTERNS:
                    if pattern.search(content):
                        capabilities.add(cap)
                        findings.append(Finding(Severity.HIGH, code, rel, message))

                if is_script:
                    if _NETWORK_CAP_RE.search(content):
                        capabilities.add("network-egress")
                    for code, pattern, message, cap in _SCRIPT_SECRET_PATTERNS:
                        if pattern.search(content):
                            capabilities.add(cap)
                            findings.append(Finding(Severity.HIGH, code, rel, message))

        pending.extend(subdirs)

    return AuditReport(
        tuple(findings),
        has_scripts,
        tuple(sorted(capabilities)),
        allowed_tools,
        description_sha256,
    )
