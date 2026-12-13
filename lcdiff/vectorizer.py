"""
vectorizer.py
=============
Stage 1 representation (paper Sec 3.2 - 3.3).

event id      64-bit hash of a normalised line (an "event")
weight        w(t) = 0.5 * sigmoid(log(N / n_t)) + 0.5 * w_con(t)
                N   = number of files (sequences) seen so far
                n_t = number of files containing event t
                w_con(t) = 1 if t never occurred in the baseline (construction) batch
vector        one row per file: weight of each event the file contains (a SET: duplicates
              and order are ignored here), L2-normalised
similarity    cosine = dot product of two L2-normalised rows
"""

from hashlib import blake2b

import numpy as np
from scipy import sparse


def event_id(line):
    return int.from_bytes(blake2b(line.encode("utf-8"), digest_size=8).digest(),
                          "little", signed=True)


def event_ids(lines):
    """Sorted array of the UNIQUE event ids of a file."""
    return np.array(sorted({event_id(ln) for ln in lines}), dtype=np.int64)


def event_weights(df, n_seq, in_baseline, contrast):
    """df, in_baseline: numpy arrays aligned with the event columns."""
    idf = np.log(n_seq / np.maximum(df, 1))
    norm_idf = 1.0 / (1.0 + np.exp(-idf))            # sigmoid: maps [0, inf) to [0.5, 1)
    if not contrast:
        return norm_idf
    w_con = (~in_baseline).astype(float)
    return 0.5 * norm_idf + 0.5 * w_con


def build_matrix(seqs, col_of, weights):
    """seqs: list of event-id arrays. Returns (L2-normalised CSR matrix, empty-row mask)."""
    rows, cols = [], []
    for r, seq in enumerate(seqs):
        c = [col_of[int(e)] for e in seq]
        rows.extend([r] * len(c))
        cols.extend(c)
    data = weights[np.asarray(cols, dtype=np.int64)] if cols else np.empty(0)
    X = sparse.csr_matrix((data, (rows, cols)), shape=(len(seqs), len(weights)))
    norms = np.sqrt(np.asarray(X.multiply(X).sum(axis=1)).ravel())
    inv = np.divide(1.0, norms, out=np.zeros_like(norms), where=norms > 0)
    return sparse.diags(inv) @ X, norms == 0


def cosine_similarity(A, B, a_empty, b_empty):
    S = np.asarray((A @ B.T).todense())
    np.clip(S, 0.0, 1.0, out=S)
    S[np.ix_(a_empty, b_empty)] = 1.0                 # two empty files are identical
    return S
