"""Hardened Git checkout helpers for skill installation and updates."""

import os
from typing import Final, NamedTuple
lazy import subprocess
lazy from pathlib import Path


class FetchedRepo(NamedTuple):
    checkout_dir: Path
    commit: str
    ref: str


_SAFE_GIT_FLAGS: Final[tuple[str, ...]] = (
    "-c",
    f"core.hooksPath={os.devnull}",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.symlinks=false",
    "-c",
    "submodule.recurse=false",
)


def _run_git(args: list[str], *, cwd: Path | None = None) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    completed = subprocess.run(
        ["git", *_SAFE_GIT_FLAGS, *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = (
            completed.stderr.strip() or completed.stdout.strip() or f"exit {completed.returncode}"
        )
        raise RuntimeError(f"git {args[0]} failed: {detail}")
    return completed.stdout.strip()


def fetch_git_source(
    source_url: str,
    destination: Path,
    *,
    ref: str | None = None,
    verify_signature: bool = False,
) -> FetchedRepo:
    """Clone a repository safely without running hooks or submodules."""
    if ref and ref.startswith("-"):
        raise ValueError(f"Invalid git ref: {ref}")

    clone_args = ["clone", "--no-recurse-submodules", "--depth", "1"]
    if ref:
        # Try direct shallow branch/tag clone first; fall back to full fetch for commit SHAs.
        try:
            _run_git([*clone_args, "--branch", ref, "--", source_url, str(destination)])
        except RuntimeError:
            if destination.exists():
                import shutil

                shutil.rmtree(destination)
            _run_git(["clone", "--no-recurse-submodules", "--", source_url, str(destination)])
            _run_git(["checkout", "--detach", ref], cwd=destination)
    else:
        _run_git([*clone_args, "--", source_url, str(destination)])

    if verify_signature:
        _run_git(["verify-commit", "HEAD"], cwd=destination)

    commit = _run_git(["rev-parse", "HEAD"], cwd=destination)
    resolved_ref = ref or _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=destination)
    return FetchedRepo(destination, commit, resolved_ref)
