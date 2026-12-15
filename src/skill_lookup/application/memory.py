"""Save observations and validate their inputs before reuse."""

from collections.abc import Generator
from contextlib import closing
from typing import Protocol

from skill_lookup.domain.memory import Dependencies, Fingerprint, Memory


class MemoryStore(Protocol):
    def save(self, memory: Memory) -> None: ...
    def candidates(self, text: str, *, search: bool) -> Generator[Memory]: ...


class Fingerprinter(Protocol):
    def fingerprint(self, dependencies: Dependencies) -> Fingerprint: ...


class ResultMemory:
    def __init__(self, store: MemoryStore, inputs: Fingerprinter, *, separator: str = "/") -> None:
        self.store = store
        self.inputs = inputs
        self.separator = separator

    def remember(self, key: str, dependencies: Dependencies, result: str, evidence: str) -> None:
        digest = self.inputs.fingerprint(dependencies)
        self.store.save(Memory(key, dependencies, digest, result, evidence))

    def _current(self, record: Memory, requested: Dependencies) -> bool:
        if not record.dependencies.matches(requested, separator=self.separator):
            return False
        try:
            return self.inputs.fingerprint(record.dependencies) == record.fingerprint
        except OSError, ValueError:
            return False

    def recall(self, key: str, requested: Dependencies) -> Memory | None:
        with closing(self.store.candidates(key, search=False)) as records:
            return next((row for row in records if self._current(row, requested)), None)

    def search(self, query: str, requested: Dependencies) -> list[str]:
        keys: list[str] = []
        with closing(self.store.candidates(query, search=True)) as records:
            for row in records:
                if self._current(row, requested):
                    keys.append(row.key)
                    if len(keys) == 3:
                        break
        return keys
