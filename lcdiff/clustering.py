"""
clustering.py
=============
Stage 1 (paper Sec 3.3 - 3.4) and Stage 2 (order split) on ONE batch of files.

complete_linkage   agglomerative clustering; distance between two clusters = the MAXIMUM
                   distance between their members; merging stops at theta
representative     Score(i) = 1/(n-1) * sum_j D[i, j]; the member with the minimum score
order_split        splits each Stage-1 cluster into groups whose members have the same
                   ORDER of events (seq_distance to the group representative <= seq_eps)
"""

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform


def complete_linkage(D, theta):
    """D: square distance matrix. Returns a list of groups (lists of row indices)."""
    n = D.shape[0]
    if n == 1:
        return [[0]]
    Z = linkage(squareform(D, checks=False), method="complete")
    labels = fcluster(Z, t=theta, criterion="distance")
    groups = {}
    for i, lab in enumerate(labels):
        groups.setdefault(lab, []).append(i)
    return sorted(groups.values(), key=lambda g: (-len(g), g[0]))


def representative(members, D):
    """Member with the minimal average distance to the others (paper Sec 3.4)."""
    if len(members) == 1:
        return members[0]
    sub = D[np.ix_(members, members)]
    score = sub.sum(axis=1) / (len(members) - 1)
    return members[int(np.argmin(score))]


def order_split(groups, D, texts, engine, seq_eps):
    """
    Leader-style split, done for all groups in parallel rounds:
      round k: for every unfinished group pick its representative (Stage-1 medoid),
               compute seq_distance (exact LCS) of every member to it,
               members within seq_eps form a final group,
               the rest form a new unfinished group for round k+1.
    Cost: (group size) diffs per round; one round when all members share one order.
    Returns [(members, rep, {member: seq_distance_to_rep})].
    """
    final, active = [], [list(g) for g in groups]
    while active:
        reps = [representative(g, D) for g in active]
        engine.compute([(f"b:{i}", f"b:{r}") for g, r in zip(active, reps) for i in g if i != r],
                       texts)
        nxt = []
        for g, r in zip(active, reps):
            keep, rest, d_of = [r], [], {r: 0.0}
            for i in g:
                if i == r:
                    continue
                d = engine.get(f"b:{i}", f"b:{r}")
                if d <= seq_eps:
                    keep.append(i)
                    d_of[i] = d
                else:
                    rest.append(i)
            final.append((sorted(keep), r, d_of))
            if rest:
                nxt.append(rest)
        active = nxt
    return sorted(final, key=lambda t: (-len(t[0]), t[0][0]))
