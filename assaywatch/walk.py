"""One walk of the retrieved folder that follows symlinked folders.

`Path.rglob` before Python 3.13 does not descend into a symlinked folder, so a
retrieved folder assembled from symlinks read as if those archives were absent
(#109: 276 unplaced taxids instead of 283, and no deposit dates). Every reader
of the retrieved tree goes through `find_files` instead.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path, PurePath


def find_files(root: Path | str, pattern: str) -> Iterator[Path]:
    """Files under `root` whose path ends like `pattern`, following symlinked folders.

    `pattern` is matched from the right against the path below `root`, as
    `Path.rglob` does ("*.meta.tsv.gz", "asm/*.meta.tsv.gz"). Order is the
    walk's own: callers sort. A symlink that leads back to a folder already
    walked (a loop, or two links to one folder) raises ValueError naming the
    link, since following it would repeat or never end.
    """
    root = Path(root)
    seen: set[str] = {os.path.realpath(root)}
    for here, dirs, files in os.walk(root, followlinks=True):
        for d in dirs:
            link = Path(here) / d
            real = os.path.realpath(link)
            if real in seen:
                raise ValueError(f"symlink {link} leads to {real}, which is already being read")
            seen.add(real)
        for f in files:
            path = Path(here) / f
            if PurePath(path.relative_to(root)).match(pattern):
                yield path
