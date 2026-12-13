"""
sequence.py
===========
Stage 2: the ORDER-aware distance between two files, and a parallel, cached engine.

    seq_distance(A, B) = 1 - 2 * LCS(A, B) / (|A| + |B|)
                       = (number of insert + delete edits) / (|A| + |B|)

LCS = longest common subsequence: the largest number of lines that appear in BOTH files
IN THE SAME ORDER. Therefore
  * reordering   raises the distance (moved lines leave the common subsequence)
  * repetition   raises the distance (extra loop iterations are unmatched lines)
  * new/missing  lines raise the distance
Range: 0.0 (identical sequence) .. 1.0 (no line in common). |A|+|B|-2*LCS is the classic
insert/delete edit distance, a true metric; dividing by |A|+|B| gives a 0..1 scale.

LCS is computed EXACTLY with Myers' O(ND) algorithm (Algorithmica 1986; used by git):
  * equal prefix and suffix lines are stripped first (usually most of a log)
  * D = number of edits; the search stops as soon as D would exceed max_dist*(|A|+|B|),
    so a pair that is clearly different costs little. Above max_dist the returned value
    is only a LOWER bound (it is only ever compared with seq_eps, never reported).

Why not the patience diff here? Patience diff maximises the number of UNIQUE-line anchors,
not the number of matched lines; a few moved unique lines can misalign a repeated region
and overstate the distance. It is kept for the readable two-file HTML view.
"""

import math
from concurrent.futures import ProcessPoolExecutor

_STATE = None


def seq_distance(A, B, max_dist=1.0):
    if A == B:
        return 0.0
    total = len(A) + len(B)
    # strip the common prefix and suffix
    lo, n_a, n_b = 0, len(A), len(B)
    while lo < n_a and lo < n_b and A[lo] == B[lo]:
        lo += 1
    while n_a > lo and n_b > lo and A[n_a - 1] == B[n_b - 1]:
        n_a -= 1
        n_b -= 1
    a, b = A[lo:n_a], B[lo:n_b]
    n, m = len(a), len(b)
    if n == 0 or m == 0:
        return round((n + m) / total, 6)

    d_max = min(n + m, math.floor(max_dist * total + 1e-9))
    off = d_max + 1
    v = [0] * (2 * d_max + 3)                # v[off + k] = furthest x on diagonal k
    for d in range(d_max + 1):
        for k in range(-d, d + 1, 2):
            if k == -d or (k != d and v[off + k - 1] < v[off + k + 1]):
                x = v[off + k + 1]           # move down  = insert a line of b
            else:
                x = v[off + k - 1] + 1       # move right = delete a line of a
            y = x - k
            while x < n and y < m and a[x] == b[y]:
                x += 1                       # follow the diagonal = matching lines
                y += 1
            v[off + k] = x
            if x >= n and y >= m:
                return round(d / total, 6)   # d edits = n + m - 2*LCS
    return round((d_max + 1) / total, 6)     # lower bound: distance > max_dist


def _init(texts, max_dist):
    global _STATE
    _STATE = (texts, max_dist)


def _task(pair):
    a, b = pair
    texts, max_dist = _STATE
    return a, b, seq_distance(texts[a], texts[b], max_dist)


class SeqEngine:
    """Computes seq_distance for many pairs in parallel; each pair is computed once."""

    def __init__(self, workers=1, max_dist=1.0):
        self.workers = max(1, int(workers))
        self.max_dist = max_dist
        self.cache = {}
        self.calls = 0

    @staticmethod
    def _key(a, b):
        return (a, b) if a <= b else (b, a)

    def get(self, a, b):
        return 0.0 if a == b else self.cache[self._key(a, b)]

    def compute(self, pairs, texts):
        """pairs: iterable of (key_a, key_b); texts: {key: normalised lines}."""
        todo = sorted({self._key(a, b) for a, b in pairs if a != b} - self.cache.keys())
        if not todo:
            return
        if self.workers == 1 or len(todo) < 32:
            for a, b in todo:
                self.cache[(a, b)] = seq_distance(texts[a], texts[b], self.max_dist)
        else:
            needed = {k for p in todo for k in p}
            sub = {k: texts[k] for k in needed}
            chunk = max(1, len(todo) // (self.workers * 8))
            with ProcessPoolExecutor(self.workers, initializer=_init,
                                     initargs=(sub, self.max_dist)) as ex:
                for a, b, d in ex.map(_task, todo, chunksize=chunk):
                    self.cache[(a, b)] = d
        self.calls += len(todo)
