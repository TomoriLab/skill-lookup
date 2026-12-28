"""Interactive CLI presentation. Keep redirected output free of terminal formatting."""

import os
import sys
from collections.abc import Iterable, Sequence

lazy from rich import box
lazy from rich.console import Console
lazy from rich.padding import Padding
lazy from rich.table import Table
lazy from rich.text import Text
lazy from typer._click.core import Command, Context
lazy from typer.core import TyperGroup


def _console(*, stderr: bool = False) -> Console:
    plain = "NO_COLOR" in os.environ or os.environ.get("TERM", "").lower() in {"dumb", "unknown"}
    return Console(
        file=sys.stderr if stderr else sys.stdout,
        color_system=None if plain else "auto",
        force_jupyter=False,
        markup=False,
        emoji=False,
        highlight=False,
    )


def _text(value: str, style: str = "") -> Text:
    # Skill metadata and paths are literal data, including any markup and control codes.
    return Text(value.replace("\x1b", r"\x1b").replace("\x9b", r"\x9b"), style=style)


def progress_color() -> str | None:
    if sys.stderr.isatty() and _console(stderr=True).color_system in {
        "standard",
        "256",
        "truecolor",
    }:
        return "cyan"
    return None


def message(value: str, *, error: bool = False) -> None:
    stream = sys.stderr if error else sys.stdout
    if not stream.isatty():
        print(value, file=stream)
        return
    if error:
        line = Text("Error  ", style="bold red")
        line.append_text(_text(value))
    else:
        verb, space, detail = value.partition(" ")
        line = _text(verb, "bold cyan")
        line.append_text(_text(space + detail))
    _console(stderr=error).print(line)


def show_help(
    name: str, version: str, command: Command, groups: Sequence[tuple[str, Command]] = ()
) -> None:
    console = _console()
    ctx = Context(command, info_name=name, help_option_names=["-h", "--help"])
    console.print(Text.assemble((name, "bold cyan"), ("  " + version, "dim")))
    console.print(command.help or "")
    usage = " ".join(command.collect_usage_pieces(ctx))
    console.print(Text.assemble(("Usage  ", "bold"), name, " ", (usage, "cyan")))

    def section(label: str, entries: Iterable[tuple[str, str]]) -> None:
        console.print()
        console.rule(Text(label, style="bold"), align="left", style="dim")
        if console.width < 54:
            for key, description in entries:
                console.print(key, style="cyan")
                console.print(Padding(Text(description), (0, 0, 0, 2), expand=False))
            return
        table = Table.grid(padding=(0, 2), expand=True)
        table.add_column(style="cyan", max_width=console.width // 3, overflow="fold")
        table.add_column(ratio=1)
        for key, description in entries:
            table.add_row(Text(key), Text(description))
        console.print(table)

    section(
        "Lookup" if groups else "Arguments and options",
        (row for p in command.get_params(ctx) if (row := p.get_help_record(ctx)) is not None),
    )
    for label, group in groups:
        if isinstance(group, TyperGroup):
            section(label, ((key, sub.help or "") for key, sub in group.commands.items()))
    if groups:
        console.print("\nUse skill-lookup COMMAND -h for command options.", style="dim")


def matches(query: str, entries: Sequence[tuple[str, str, str]]) -> None:
    console = _console()
    title = _text(query, "bold")
    count = len(entries)
    title.append(f"  {count} {'match' if count == 1 else 'matches'}", style="dim")
    console.print(title)
    for index, (name, path, excerpt) in enumerate(entries, 1):
        heading = Text(f"{index:>2}  ", style="dim")
        heading.append_text(_text(name, "bold cyan"))
        console.print(heading)
        if excerpt:
            console.print(Padding(_text(excerpt), (0, 0, 0, 4), expand=False))
        console.print(Padding(_text(path, "dim"), (0, 0, 0, 4), expand=False))


def _status_style(value: str) -> str:
    state = value.partition(" ")[0]
    if state in {"ok", "clean", "enabled", "up-to-date", "updated", "installed", "pinned"}:
        return "green"
    if state in {"tampered", "missing-directory", "missing"} or "critical:" in value:
        return "bold red"
    return "yellow"


def rows(
    headers: tuple[str, ...],
    records: Iterable[tuple[str, ...]],
    *,
    status: int | None = None,
    compact: bool = False,
) -> None:
    if compact or not sys.stdout.isatty():
        for record in records:
            print("\t".join(record))
        return

    console = _console()
    stacked = console.width < 16 * len(headers)
    table = Table(box=box.SIMPLE, header_style="bold", pad_edge=False, collapse_padding=True)
    for header in headers:
        table.add_column(header, overflow="fold")
    count = 0
    for count, record in enumerate(records, 1):
        cells = [
            _text(value, _status_style(value) if i == status else "bold cyan" if i == 0 else "")
            for i, value in enumerate(record)
        ]
        if stacked:
            if count > 1:
                console.print()
            for header, cell in zip(headers, cells, strict=False):
                if cell.plain:
                    console.print(Text.assemble((header + "  ", "dim"), cell))
        else:
            table.add_row(*cells)
    if not count:
        console.print("No results.", style="dim")
    elif not stacked:
        console.print(table)
