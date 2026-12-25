"""Canonical meta-skill (SKILL.md) template for on-demand skill-lookup usage."""

from typing import Final
lazy import hashlib

META_SKILL_NAME: Final = "skill-lookup"


def render_meta_skill(version: str) -> str:
    """Render the concise Agent Skills specification SKILL.md for skill-lookup."""
    return (
        "---\n"
        f"name: {META_SKILL_NAME}\n"
        "description: >-\n"
        "  On-demand skill discovery, section reading, loading/unloading and supply-chain\n"
        "  management CLI. Use whenever you need specialized skills without bloating context.\n"
        "metadata:\n"
        f'  version: "{version}"\n'
        "  managed-by: skill-lookup\n"
        "---\n\n"
        "# skill-lookup\n\n"
        "Use `skill-lookup` to discover and read skills on demand instead of pre-loading them.\n\n"
        "## Workflow\n\n"
        "1. Find candidate skills:\n"
        '   `skill-lookup --compact --find "<keywords>"` (add `--fuzzy` if 0 hits)\n'
        "2. Inspect headings and token sizes before reading:\n"
        "   `skill-lookup --toc <skill>`\n"
        "3. Read only the needed sections:\n"
        '   `skill-lookup --section "<Heading>" <skill>` (repeat `--section` or add `--max-tokens N`)\n'
        "4. If native mounting is required, load for the task and unload immediately after:\n"
        "   `skill-lookup load <skill> --target gemini` -> `skill-lookup unload <skill>`\n\n"
        "## Management & Security\n\n"
        "- Install: `skill-lookup install <git-url> [--path <dir>] [--pin] [--allow-scripts]`\n"
        "- Update (blocks rug pulls): `skill-lookup update`\n"
        "- Verify integrity: `skill-lookup verify --compact`\n"
        "- Security audit: `skill-lookup audit --compact`\n"
        "- Update this meta-skill: `skill-lookup bootstrap update --target all`\n"
    )


def meta_skill_digest(version: str) -> str:
    """Return the SHA-256 hex digest of the rendered meta-skill for ``version``."""
    return hashlib.sha256(render_meta_skill(version).encode("utf-8")).hexdigest()
