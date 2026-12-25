"""Sphinx configuration for skill-lookup documentation."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

project = "skill-lookup"
author = "Euiseo Cha (Tomori Lab)"
copyright = "2026, Euiseo Cha (Tomori Lab)"
release = "0.2.2"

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
