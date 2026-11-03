"""G1: proves the OFBiz tree did not change.

`manifest_hash` is fast (metadata only) and runs around every sandbox call.
`content_hash` reads every byte and runs at runner start and at the end of an eval run.
"""

import hashlib
import os
from pathlib import Path


def _files(root: Path) -> list[Path]:
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        out += [Path(dirpath) / f for f in filenames]
    return sorted(out, key=lambda p: p.relative_to(root).as_posix())


def manifest_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in _files(root):
        st = p.stat()
        h.update(f"{p.relative_to(root).as_posix()}\t{st.st_size}\t{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def content_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in _files(root):
        h.update(p.relative_to(root).as_posix().encode() + b"\0")
        with open(p, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        h.update(b"\0")
    return h.hexdigest()
