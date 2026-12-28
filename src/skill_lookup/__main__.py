#!/usr/bin/env python3
"""Entry point for python -m skill_lookup and the checkout's executable."""

import os
import sys
from importlib.util import find_spec
from pathlib import Path

if __name__ == "__main__":
    if not __package__:
        source = Path(__file__).resolve().parents[1]
        # A checkout may be invoked from outside its activated development environment.
        if sys.version_info < (3, 15) or any(
            find_spec(module) is None for module in ("typer", "rich", "tqdm")
        ):
            venv = source.parent / ".venv"
            python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            if python.is_file() and Path(sys.prefix).resolve() != venv.resolve():
                os.execv(python, [str(python), *sys.argv])
            raise SystemExit(
                "Python 3.15+ and the CLI dependencies are required. "
                "Run 'uv sync --locked --python 3.15'."
            )
        sys.path.insert(0, str(source))

    from skill_lookup.cli import main

    raise SystemExit(main())
