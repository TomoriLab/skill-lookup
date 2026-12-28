#!/usr/bin/env python3
# BSD 3-Clause License
#
# Copyright (c) 2026 Euiseo Cha <escha@zeroday0619.dev>
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice, this
#    list of conditions and the following disclaimer.
#
# 2. Redistributions in binary form must reproduce the above copyright notice,
#    this list of conditions and the following disclaimer in the documentation
#    and/or other materials provided with the distribution.
#
# 3. Neither the name of the copyright holder nor the names of its contributors
#    may be used to endorse or promote products derived from this software
#    without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
# DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
# FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
# DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
# SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
# CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
# OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
# OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

"""Find installed skills and read selected Markdown documents."""

import sys
from collections.abc import Sequence
from pathlib import Path
lazy import sqlite3

lazy from typer._click.core import Context
lazy from typer.core import TyperGroup
lazy from typer.main import get_command

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skill_lookup import __version__
from skill_lookup.commands import MANAGE_COMMANDS, MEMORY_COMMANDS
lazy from skill_lookup.commands.lookup import app
lazy from skill_lookup.commands.management import manage_app
lazy from skill_lookup.commands.memory import memory_app
lazy from skill_lookup.presentation import terminal


def _print_combined_help() -> None:
    """Print lookup options and management commands in one help screen."""
    if sys.stdout.isatty():
        terminal.show_help(
            "skill-lookup",
            __version__,
            get_command(app),
            [("Management", get_command(manage_app)), ("Saved results", get_command(memory_app))],
        )
        return
    for application in (app, manage_app):
        command = get_command(application)
        print(command.get_help(Context(command, info_name="skill-lookup")))


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--version"]:
        terminal.message(f"skill-lookup {__version__}")
        return 0
    if args in (["-h"], ["--help"]) or (not args and sys.stdout.isatty()):
        _print_combined_help()
        return 0
    if args and args[0] in MEMORY_COMMANDS:
        command = memory_app
    elif args and args[0] in MANAGE_COMMANDS:
        command = manage_app
    else:
        command = app
    try:
        parsed = get_command(command)
        if (
            isinstance(parsed, TyperGroup)
            and len(args) == 2
            and args[1] in {"-h", "--help"}
            and sys.stdout.isatty()
        ):
            terminal.show_help(f"skill-lookup {args[0]}", __version__, parsed.commands[args[0]])
            return 0
        parsed.main(args=args, prog_name="skill-lookup")
    except SystemExit as exit_status:
        return exit_status.code if isinstance(exit_status.code, int) else 1
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        terminal.message(str(error), error=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
