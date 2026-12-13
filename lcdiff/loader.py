"""
loader.py
=========
Reads log files in parallel and turns each one into:

  lines  : the normalised lines IN ORDER (needed by Stage 2, the patience diff)
  chash  : a hash of those lines (identifies a file's behaviour, used to skip re-ingest)

The SET of events used by Stage 1 is derived from `lines` later (logcluster.py, step 1).
"""

import hashlib
import os
from concurrent.futures import ProcessPoolExecutor

from .normalization import read_lines


def content_hash(lines):
    h = hashlib.blake2b(digest_size=16)
    for ln in lines:
        h.update(ln.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def _load(path):
    lines = read_lines(path)
    return path, lines, content_hash(lines)


def default_workers():
    return max(1, (os.cpu_count() or 2) - 1)


def load_files(paths, workers=1):
    """Returns {path: (normalised_lines, content_hash)}."""
    if workers <= 1 or len(paths) < 8:
        out = [_load(p) for p in paths]
    else:
        chunk = max(1, len(paths) // (workers * 4))
        with ProcessPoolExecutor(workers) as ex:
            out = list(ex.map(_load, paths, chunksize=chunk))
    return {p: (lines, h) for p, lines, h in out}
