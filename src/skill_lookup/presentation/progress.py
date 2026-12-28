"""Render batch progress only when the command and output streams allow it."""

import sys
from collections.abc import Callable, Generator
from contextlib import ExitStack, contextmanager
lazy import shutil
lazy from threading import Event, Lock, Thread
lazy from unicodedata import iter_graphemes

lazy from tqdm import tqdm
lazy from tqdm.utils import disp_len

lazy from skill_lookup.application.management import SkillActivity
lazy from skill_lookup.presentation import terminal


def _skill_label(name: str, width: int) -> str:
    # Names can come from untrusted front matter or directory entries.
    if name.isascii() and name.isprintable():
        if len(name) <= width:
            return name
        tail = (width - 3) // 2
        return name[: width - 3 - tail] + "..." + name[len(name) - tail :]
    text = "".join(c if c.isprintable() or c == "\u200d" else " " for c in name)
    if disp_len(text) <= width:
        return text
    # Keep both ends so similarly prefixed names still differ on narrow terminals.
    clusters = [str(cluster) for cluster in iter_graphemes(text)]
    left, right = 0, len(clusters)
    remaining = width - 3
    tail_width = remaining // 2
    while left < right and disp_len(clusters[left]) <= remaining - tail_width:
        remaining -= disp_len(clusters[left])
        left += 1
    while right > left and disp_len(clusters[right - 1]) <= remaining:
        right -= 1
        remaining -= disp_len(clusters[right])
    return "".join(clusters[:left]) + "..." + "".join(clusters[right:])


def _description(label: str, item: SkillActivity, width: int, *, pad: bool) -> str:
    prefix = ("Fetching" if item.fetching else label) + "  "
    suffix = f" +{item.others}" if item.others else ""
    if width < len(prefix) + len(suffix) + 10:
        prefix = ""
    available = max(4, width - len(prefix) - len(suffix))
    description = prefix + _skill_label(item.name, available) + suffix
    if pad:
        description += " " * (width - disp_len(description))
    return description


@contextmanager
def track_batch(
    label: str, progress: bool | None, *, quiet: bool = False
) -> Generator[tuple[Callable[[int, int], None] | None, Callable[[SkillActivity], None] | None]]:
    if progress is False or (
        progress is None and (quiet or not sys.stdout.isatty() or not sys.stderr.isatty())
    ):
        yield None, None
        return

    with ExitStack() as stack:
        bar = None
        description_width = 0
        pending: SkillActivity | None = None
        fetching: bool | None = None
        lock = Lock()
        stop = Event()
        ticker: Thread | None = None

        def flush() -> None:
            nonlocal pending
            if pending is not None and bar is not None:
                bar.set_description_str(
                    _description(label, pending, description_width, pad=bar.ncols >= 48)
                )
                pending = None

        def refresh_pending() -> None:
            # A slow operation may not send another event for a long time.
            while not stop.wait(0.1):
                with lock:
                    flush()

        def report(completed: int, total: int) -> None:
            nonlocal bar, description_width, pending
            if progress is None and total < 2:
                return
            if bar is None:
                size = shutil.get_terminal_size()
                count_width = 2 * len(str(total)) + 1
                if size.columns >= 48:
                    layout = "{desc}  {percentage:3.0f}% |{bar}| {n_fmt}/{total_fmt}  {elapsed}"
                    description_width = min(48, size.columns // 2, size.columns - count_width - 22)
                else:
                    layout = "{desc} {n_fmt}/{total_fmt} {percentage:3.0f}%"
                    description_width = size.columns - count_width - 6
                bar = stack.enter_context(
                    tqdm(
                        total=total,
                        desc=label,
                        unit="skill",
                        file=sys.stderr,
                        ncols=size.columns,
                        nrows=size.lines,
                        bar_format=layout,
                        colour=terminal.progress_color(),
                    )
                )
            with lock:
                # The next description refresh or close will render the latest count.
                bar.n = completed
                if completed == total:
                    pending = None
                    bar.set_description_str(label, refresh=False)

        def describe(item: SkillActivity) -> None:
            nonlocal pending, fetching, ticker
            if bar is None or bar.disable:
                return
            with lock:
                pending = item
                if fetching != item.fetching or bar.total <= 8 or bar.n == bar.total - 1:
                    fetching = item.fetching
                    flush()
                elif ticker is None:
                    ticker = Thread(target=refresh_pending, name="progress-refresh", daemon=True)
                    ticker.start()

        try:
            yield report, describe
        finally:
            if ticker is not None:
                stop.set()
                ticker.join()
            # Preserve the current skill on failure, including a pending label.
            flush()
