"""Use cases and the file version shared by their storage interfaces."""

from pathlib import Path
from typing import NamedTuple, NewType

Signature = NewType("Signature", str)


class Source(NamedTuple):
    path: Path
    signature: Signature
