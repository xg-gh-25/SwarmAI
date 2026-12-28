"""The spelling a path has on the disk.

On macOS and Windows ``services/Swarm-Jobs`` opens ``Services/swarm-jobs``, and
``Path.resolve()`` keeps the letters it was given. A rule that compares paths as text then
says "not mine" about the very file it guards. ``on_disk`` gives such a rule the name the
disk has for every part that exists; for a last part that does not exist yet it says, with
``same_name``, whether two names would be one file there.

A disk that tells the letters apart (most Linux ones) is left as it is: there the other
spelling is another file.

Exports: on_disk, same_name, folds_case, fold.
"""
from __future__ import annotations

import os
import unicodedata
from pathlib import Path


def fold(name: str) -> str:
    """One form for every spelling a disk may take for the same name. A rule that refuses may
    compare in this form on any disk: it then refuses a name nobody uses besides."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


def folds_case(folder: Path) -> bool:
    """Whether *folder*'s disk takes two spellings of a name for one file. Read from the disk:
    the nearest folder at or above it that exists and has a letter in its name, asked for
    with its letters swapped."""
    for d in (folder, *folder.parents):
        swapped = d.name.swapcase()
        if swapped == d.name:
            continue
        try:
            return os.path.samefile(d, d.with_name(swapped))
        except FileNotFoundError:
            if d.exists():
                return False
        except OSError:
            return False
    return False


def same_name(a: str, b: str, folder: Path) -> bool:
    """Whether *a* and *b* name one file in *folder*."""
    return a == b or (fold(a) == fold(b) and folds_case(folder))


def on_disk(path: Path | str) -> Path:
    """*path* resolved, each part that exists spelled as the disk has it; what does not exist
    yet stays as written. A folder that cannot be listed keeps its given spelling."""
    resolved = Path(path).expanduser().resolve(strict=False)
    out = Path(resolved.anchor)
    parts = resolved.parts[1:]
    for i, part in enumerate(parts):
        here = out / part
        if not os.path.lexists(here):
            return out.joinpath(*parts[i:])
        try:
            names = os.listdir(out)
        except OSError:
            names = [part]
        if part not in names:
            wanted = fold(part)
            part = next((n for n in names if fold(n) == wanted), part)
        out = out / part
    return out
