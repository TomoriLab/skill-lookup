"""Run independent skill operations in parallel while preserving input order."""

import os
lazy from collections.abc import Callable, Sequence
lazy from concurrent.futures import ThreadPoolExecutor
lazy from queue import SimpleQueue

from skill_lookup.application.management import SkillActivity


def map_skills[T, R](
    operation: Callable[[T], R],
    items: Sequence[T],
    *,
    name: Callable[[T], str] = str,
    progress: Callable[[int, int], None] | None = None,
    activity: Callable[[SkillActivity], None] | None = None,
) -> list[R]:
    """Report running skills on the calling thread and return results in input order."""
    total = len(items)
    if not total:
        return []
    if progress:
        progress(0, total)
    if total == 1:
        if activity:
            activity(SkillActivity(name(items[0])))
        result = operation(items[0])
        if progress:
            progress(1, total)
        return [result]

    workers = min(8, os.cpu_count() or 4, total)
    window = min(total, 2 * workers)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        if progress is None and activity is None:
            return list(pool.map(operation, items, buffersize=window))

        # Only workers know when queued tasks start. Keep all rendering on the caller.
        events = SimpleQueue[tuple[int, bool]]()

        def run(index: int) -> R:
            if activity is not None:
                events.put((index, True))
            try:
                return operation(items[index])
            finally:
                events.put((index, False))

        # Refill on completion so one slow skill cannot stall all the other workers.
        pending = {i: pool.submit(run, i) for i in range(window)}
        results: dict[int, R] = {}
        errors: dict[int, BaseException] = {}
        active: dict[int, str] = {}
        submitted = window
        while pending:
            index, started = events.get()
            if started:
                active[index] = name(items[index])
            else:
                active.pop(index, None)
                future = pending.pop(index)
                if submitted < total:
                    pending[submitted] = pool.submit(run, submitted)
                    submitted += 1
                if (error := future.exception()) is not None:
                    errors[index] = error
                else:
                    results[index] = future.result()
                if progress:
                    progress(submitted - len(pending), total)
            if active and activity:
                activity(SkillActivity(next(iter(active.values())), len(active) - 1))
        if errors:
            raise errors[min(errors)]
        return [results[i] for i in range(total)]
