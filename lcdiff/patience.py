"""
patience.py
===========
Patience diff (Bram Cohen) + PatienceDiffPlus move detection (Jon Trent) on
normalised lines.

  1. lines unique in BOTH slices are anchors; the longest increasing subsequence
     (LIS) of anchors is kept as UNCHANGED; the gaps between anchors are diffed
     the same way (iteratively, with an explicit stack - no recursion limit)
  2. a slice with no unique lines (e.g. a repeated loop) falls back to Myers' optimal
     O(ND) diff; difflib only for huge slices
  3. leftover deleted/inserted lines that are unique in both leftover pools and
     survive an LIS are MOVES (repeated until nothing new matches)

Counts are taken from the raw diff, before the display-only "moved band".
"""

import bisect
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher

from .diff_vector import DiffVector


@dataclass
class DiffResult:
    ops: list
    moves: list
    deleted: list
    inserted: list
    n_a: int
    n_b: int

    def vector(self):
        unchanged = sum(1 for op in self.ops if op[0] == "UNCHANGED")
        return DiffVector.from_counts(unchanged, len(self.deleted), len(self.inserted),
                                      len(self.moves), self.n_a, self.n_b)


def _unique_matches(A, B, al, ah, bl, bh):
    counts = {}
    for i in range(al, ah):
        c = counts.get(A[i])
        if c is None:
            counts[A[i]] = [1, 0, i, -1]
        else:
            c[0] += 1
    for j in range(bl, bh):
        c = counts.get(B[j])
        if c is None:
            counts[B[j]] = [0, 1, -1, j]
        else:
            c[1] += 1
            if c[3] < 0:
                c[3] = j
    return sorted((c[2], c[3]) for c in counts.values() if c[0] == 1 and c[1] == 1)


def _lis(pairs):
    tails, tops, parent = [], [], [-1] * len(pairs)
    for idx, (_, b) in enumerate(pairs):
        pos = bisect.bisect_left(tails, b)
        if pos == len(tails):
            tails.append(b)
            tops.append(idx)
        else:
            tails[pos] = b
            tops[pos] = idx
        if pos > 0:
            parent[idx] = tops[pos - 1]
    out, k = [], (tops[-1] if tops else -1)
    while k >= 0:
        out.append(pairs[k])
        k = parent[k]
    return out[::-1]


MYERS_LIMIT = 20000   # slices longer than this (A + B lines) use difflib instead


def _myers(A, B, al, ah, bl, bh):
    """
    Myers' O(ND) diff (E. Myers, "An O(ND) Difference Algorithm and Its Variations",
    Algorithmica 1986) - the algorithm behind `git diff`. It finds a SHORTEST edit script,
    i.e. a true longest common subsequence. Cost ~ (N + M) * D, where D = number of edits.
    Returns ops in display order.
    """
    a, b = A[al:ah], B[bl:bh]
    n, m = len(a), len(b)
    off = n + m + 1
    v = [0] * (2 * off + 1)
    trace = []
    for d in range(n + m + 1):
        trace.append(v[off - d - 1: off + d + 2])          # keep only the band we need
        for k in range(-d, d + 1, 2):
            if k == -d or (k != d and v[off + k - 1] < v[off + k + 1]):
                x = v[off + k + 1]                          # step down: insertion
            else:
                x = v[off + k - 1] + 1                      # step right: deletion
            y = x - k
            while x < n and y < m and a[x] == b[y]:         # follow the diagonal (matches)
                x += 1
                y += 1
            v[off + k] = x
            if x >= n and y >= m:
                return _myers_backtrack(trace, d, n, m, al, bl)
    return []


def _myers_backtrack(trace, d_end, n, m, al, bl):
    ops, x, y = [], n, m
    for d in range(d_end, 0, -1):
        band = trace[d]                                     # v as it was before step d
        get = lambda k: band[k + d + 1]                     # band covers k in [-d-1, d+1]
        k = x - y
        if k == -d or (k != d and get(k - 1) < get(k + 1)):
            pk = k + 1
        else:
            pk = k - 1
        px = get(pk)
        py = px - pk
        while x > px and y > py:
            x -= 1
            y -= 1
            ops.append(("UNCHANGED", al + x, bl + y))
        if x == px:
            y -= 1
            ops.append(("INSERT", bl + y))
        else:
            x -= 1
            ops.append(("DELETE", al + x))
    while x > 0 and y > 0:
        x -= 1
        y -= 1
        ops.append(("UNCHANGED", al + x, bl + y))
    ops.reverse()
    return ops


def _fallback(A, B, al, ah, bl, bh, out):
    """Slice without unique lines (e.g. a repeated loop): optimal Myers diff."""
    if al == ah:
        out.extend(("INSERT", j) for j in range(bl, bh))
        return
    if bl == bh:
        out.extend(("DELETE", i) for i in range(al, ah))
        return
    if (ah - al) + (bh - bl) <= MYERS_LIMIT:
        out.extend(_myers(A, B, al, ah, bl, bh))
        return
    # Very large slice: difflib (greedy, not always optimal). autojunk=False so that
    # frequently repeated lines are still matched.
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, A[al:ah], B[bl:bh],
                                               autojunk=False).get_opcodes():
        if tag == "equal":
            out.extend(("UNCHANGED", al + i, bl + j) for i, j in zip(range(i1, i2), range(j1, j2)))
            continue
        if tag in ("delete", "replace"):
            out.extend(("DELETE", al + i) for i in range(i1, i2))
        if tag in ("insert", "replace"):
            out.extend(("INSERT", bl + j) for j in range(j1, j2))


def _patience_ops(A, B):
    ops, stack = [], [("S", 0, len(A), 0, len(B))]
    while stack:
        item = stack.pop()
        if item[0] == "U":
            ops.append(("UNCHANGED", item[1], item[2]))
            continue
        _, al, ah, bl, bh = item
        if al >= ah and bl >= bh:
            continue
        matches = _unique_matches(A, B, al, ah, bl, bh)
        if not matches:
            _fallback(A, B, al, ah, bl, bh, ops)
            continue
        work, a_cur, b_cur = [], al, bl
        for ai, bj in _lis(matches):
            work.append(("S", a_cur, ai, b_cur, bj))
            work.append(("U", ai, bj))
            a_cur, b_cur = ai + 1, bj + 1
        work.append(("S", a_cur, ah, b_cur, bh))
        stack.extend(reversed(work))
    return ops


def _detect_moves(A, B, deleted, inserted):
    moves, cur_d, cur_i = [], list(deleted), list(inserted)
    while cur_d and cur_i:
        a_pos, b_pos = defaultdict(list), defaultdict(list)
        for i in cur_d:
            a_pos[A[i]].append(i)
        for j in cur_i:
            b_pos[B[j]].append(j)
        pairs = sorted((v[0], b_pos[k][0]) for k, v in a_pos.items()
                       if len(v) == 1 and len(b_pos.get(k, ())) == 1)
        if not pairs:
            break
        matched = _lis(pairs)
        moves.extend(matched)
        ma, mb = {i for i, _ in matched}, {j for _, j in matched}
        cur_d = [i for i in cur_d if i not in ma]
        cur_i = [j for j in cur_i if j not in mb]
    return moves, cur_d, cur_i


def diff_lines(A, B) -> DiffResult:
    ops = _patience_ops(A, B)
    deleted = [op[1] for op in ops if op[0] == "DELETE"]
    inserted = [op[1] for op in ops if op[0] == "INSERT"]
    moves, rem_d, rem_i = _detect_moves(A, B, deleted, inserted)
    return DiffResult(ops, moves, rem_d, rem_i, len(A), len(B))


def distance(A, B) -> float:
    return 0.0 if A == B else diff_lines(A, B).vector().overall_distance


def display_ops(result, orig_a, orig_b):
    """Rows (tag, left, right) for the HTML view; the MOVED band is display-only."""
    moved_a = {i: j for i, j in result.moves}
    moved_b = {j for _, j in result.moves}
    rows = []
    for op in result.ops:
        if op[0] == "UNCHANGED":
            rows.append(["UNCHANGED", orig_a[op[1]], orig_b[op[2]], None])
        elif op[0] == "DELETE":
            i = op[1]
            rows.append(["MOVED_SRC", orig_a[i], "", moved_a[i]] if i in moved_a
                        else ["DELETED", orig_a[i], "", None])
        else:
            j = op[1]
            rows.append(["MOVED_DST", "", orig_b[j], j] if j in moved_b
                        else ["INSERTED", "", orig_b[j], None])
    dst = {r[3]: k for k, r in enumerate(rows) if r[0] == "MOVED_DST"}
    for k, r in enumerate(rows):
        if r[0] == "MOVED_SRC" and r[3] in dst:
            lo, hi = sorted((k, dst[r[3]]))
            for m in range(lo, hi + 1):
                if rows[m][0] not in ("MOVED_SRC", "MOVED_DST"):
                    rows[m][0] = "MOVED"
    return [("MOVED_LINE" if r[0] in ("MOVED_SRC", "MOVED_DST") else r[0], r[1], r[2]) for r in rows]
