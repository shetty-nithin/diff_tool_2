"""
validate.py
===========
Is incremental (day by day) as good as running everything at once?

Reference = the SAME pipeline run once on all files together, in a temporary knowledge
base. Compared with the stored day-by-day assignment using
  ARI  Adjusted Rand Index (Hubert & Arabie 1985): 1 = identical, ~0 = chance
  NMI  Normalised Mutual Information (the paper's metric, Sec 4.3): 1 = identical
Optional --truth REGEX: true class taken from the file name (group 1).
"""

import math
import os
import re
import tempfile
from collections import Counter

from .knowledge_base import KnowledgeBase


def ari(x, y):
    n = len(x)
    c2 = lambda k: k * (k - 1) / 2
    s_ij = sum(c2(v) for v in Counter(zip(x, y)).values())
    s_a = sum(c2(v) for v in Counter(x).values())
    s_b = sum(c2(v) for v in Counter(y).values())
    expected = s_a * s_b / c2(n) if n > 1 else 0.0
    maximum = (s_a + s_b) / 2
    return 1.0 if maximum == expected else (s_ij - expected) / (maximum - expected)


def nmi(x, y):
    n = len(x)
    px, py, pxy = Counter(x), Counter(y), Counter(zip(x, y))
    h = lambda c: -sum(v / n * math.log(v / n) for v in c.values())
    hx, hy = h(px), h(py)
    mi = sum(v / n * math.log((v / n) / ((px[a] / n) * (py[b] / n))) for (a, b), v in pxy.items())
    if hx == 0 and hy == 0:
        return 1.0
    return 2 * mi / (hx + hy) if hx + hy else 0.0


def run_validation(paths, kb_dir, workers=1, truth=None, log=print):
    from .logcluster import LogCluster

    kb = KnowledgeBase(kb_dir)
    cfg = kb.load_config()
    if cfg is None:
        raise SystemExit("No knowledge base found. Run `add` first.")
    stored = {p: cid for p, _, cid, _, _ in kb.files()}
    kb.close()
    paths = [p for p in sorted(os.path.abspath(p) for p in paths) if p in stored]
    if len(paths) < 2:
        raise SystemExit("Fewer than 2 of the given files are in the knowledge base.")

    log(f"Reference: the same pipeline on all {len(paths)} files at once ...")
    with tempfile.TemporaryDirectory() as tmp:
        ref_lc = LogCluster(tmp, workers, cfg.to_dict(), log=lambda *a: None)
        ref_lc.add_batch(paths)
        ref_map = {p: cid for p, _, cid, _, _ in ref_lc.kb.files()}
        ref_lc.close()
    ref = [ref_map[p] for p in paths]
    inc = [stored[p] for p in paths]

    out = {"files": len(paths), "clusters_reference": len(set(ref)),
           "clusters_incremental": len(set(inc)),
           "ARI_incremental_vs_reference": round(ari(inc, ref), 4),
           "NMI_incremental_vs_reference": round(nmi(inc, ref), 4)}
    if truth:
        rx = re.compile(truth)
        lab = []
        for p in paths:
            mt = rx.search(os.path.basename(p))
            lab.append((mt.group(1) if mt.groups() else mt.group(0)) if mt else "?")
        out["true_classes"] = len(set(lab))
        out["ARI_incremental_vs_truth"] = round(ari(inc, lab), 4)
        out["NMI_incremental_vs_truth"] = round(nmi(inc, lab), 4)
    return out
