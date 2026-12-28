"""Sphinx configuration for skill-lookup documentation."""

import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

project = "skill-lookup"
author = "Euiseo Cha (Tomori Lab)"
copyright = "2026, Euiseo Cha (Tomori Lab)"
release = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
    "sphinx.ext.intersphinx",
]

source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}

templates_path = ["_templates"]
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]

language = "en"
locale_dirs = ["locale/"]
gettext_compact = False

html_theme = "furo"
html_title = f"{project} {release}"

autodoc_member_order = "bysource"
autodoc_typehints = "description"
napoleon_use_ivar = True
intersphinx_mapping = {
    "python": ("https://docs.python.org/3.15", None),
}


def _configure_language(app: object, config: object) -> None:
    """Exclude the inactive language's docs and render a clean EN/KO switcher."""
    lang = getattr(config, "language", "en") or "en"
    excludes: list[str] = list(getattr(config, "exclude_patterns", []))
    if lang.startswith("ko"):
        for item in ("index.rst", "api.md"):
            if item not in excludes:
                excludes.append(item)
        config.root_doc = "index_ko"  # type: ignore[attr-defined]
        switch_html = '<strong>한국어</strong> · <a href="../en/index.html">English</a>'
    else:
        for item in ("index_ko.rst", "api.ko.md"):
            if item not in excludes:
                excludes.append(item)
        config.root_doc = "index"  # type: ignore[attr-defined]
        switch_html = '<strong>English</strong> · <a href="../ko/index_ko.html">한국어</a>'
    config.exclude_patterns = excludes  # type: ignore[attr-defined]
    theme_opts = dict(getattr(config, "html_theme_options", {}))
    theme_opts["announcement"] = f"Language: {switch_html}"
    config.html_theme_options = theme_opts  # type: ignore[attr-defined]


def setup(app: object) -> None:
    app.connect("config-inited", _configure_language)  # type: ignore[attr-defined]
