"""
novelty.py
==========
Per-file line check (extension). Clustering answers "which behaviour is this file?"; it
deliberately tolerates small differences, so a normal run with ONE extra error line still
joins the normal cluster. This module answers a different question for EVERY file of a
production batch: "does this file contain lines we have not seen before?"

  NEW      a line (event) that never occurred in ANY file of an earlier batch
           -> always reported (exact set lookup in the knowledge-base event table)
  UNUSUAL  a line seen before somewhere, but NEVER in any earlier file of the file's
           (recurrent) cluster, and matching the alert keywords (error|fail|fatal|...)
           -> catches a known error showing up in a kind of run where it does not belong

Cost: one set lookup per distinct line; no diffs.
"""

import re


def file_alerts(line_of, seen_before, cluster_eids, keyword_rx, cap):
    """
    line_of       {event_id: normalised line} of ONE file, in first-occurrence order
    seen_before   set of event ids that occurred in earlier batches
    cluster_eids  set of event ids seen in earlier files of the file's cluster,
                  or None for a NEW cluster (then only NEW lines are checked)
    Returns [(kind, line)] in log order, at most `cap` entries.
    """
    out = []
    for eid, line in line_of.items():
        if eid not in seen_before:
            out.append(("new", line))
        elif cluster_eids is not None and eid not in cluster_eids and keyword_rx.search(line):
            out.append(("unusual", line))
        if len(out) >= cap:
            break
    return out


def summarise(per_file, keyword_rx):
    """
    per_file: [(path, cluster_id, [(kind, line)])]
    Returns one entry per distinct (kind, line): how many files, which clusters,
    keyword match. Keyword lines first, then the most widespread.
    """
    agg = {}
    for path, cid, alerts in per_file:
        for kind, line in alerts:
            a = agg.setdefault((kind, line), {"kind": kind, "line": line, "files": 0,
                                              "clusters": set(),
                                              "keyword": bool(keyword_rx.search(line))})
            a["files"] += 1
            a["clusters"].add(cid)
    rows = sorted(agg.values(), key=lambda a: (not a["keyword"], -a["files"], a["line"]))
    for a in rows:
        a["clusters"] = sorted(a["clusters"])
    return rows


def compile_keywords(pattern):
    return re.compile(pattern, re.IGNORECASE) if pattern else re.compile(r"(?!x)x")
