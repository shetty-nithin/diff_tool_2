"""
logcluster.py
=============
The pipeline. One call to add_batch() = one day.

Construction phase (knowledge base empty, e.g. day 1)
Production phase   (every later day)

For every batch:
  1. load        normalised lines (ordered) + event set per file
  2. weigh       IDF over all files seen so far + this batch; contrast vs the baseline;
                 events seen in fewer than min_df files get weight 0
  3. Stage 1     cosine distance matrix of the batch, complete linkage at theta
  4. Stage 2     split each Stage-1 cluster by event ORDER (LCS diff, seq_eps)
  5. match       each batch cluster's representative vs the knowledge-base representatives:
                   candidates = cosine distance <= theta (closest max_candidates)
                   confirmed  = seq_distance <= seq_eps (Stage 2)
                 recurrent -> joins the known cluster; new -> added to the knowledge base
  6. line check  (production only) every file: lines never seen before (NEW) and keyword
                 lines never seen before in its (recurrent) cluster (UNUSUAL)
  7. store       file rows, alerts, event counts, batch statistics (one transaction)

Earlier batches are never re-clustered.
"""

import json
import os
import time
from collections import Counter
import numpy as np
from .clustering import complete_linkage, order_split, representative
from .config import Config
from .knowledge_base import KnowledgeBase
from .loader import load_files
from .novelty import compile_keywords, file_alerts, summarise
from .sequence import SeqEngine
from .vectorizer import build_matrix, cosine_similarity, event_id, event_weights


class LogCluster:
    def __init__(self, kb_dir="knowledge_base", workers=1, overrides=None, log=print):
        self.log = log
        self.workers = workers
        self.kb = KnowledgeBase(kb_dir)
        overrides = {k: v for k, v in (overrides or {}).items() if v is not None}
        cfg = self.kb.load_config()
        
        if cfg is None:
            cfg = Config(**overrides)
            self.kb.save_config(cfg)
        elif overrides:
            log(f"[note] knowledge base already exists; ignoring {sorted(overrides)} "
                f"(delete the knowledge base directory to start over)")
        self.cfg = cfg

    # ==========================================================================
    def add_batch(self, paths, source=""):
        kb, log = self.kb, self.log
        t0 = time.perf_counter()
        paths = sorted(os.path.abspath(p) for p in paths)

        log(f"Loading {len(paths)} files ...")
        loaded = load_files(paths, self.workers)
        files = [(p, *loaded[p]) for p in paths if not kb.known(p, loaded[p][1])]
        if len(files) < len(paths):
            log(f"Skipped {len(paths) - len(files)} file(s) already in the knowledge base.")
        if not files:
            log("Nothing new to add.")
            return None
        if len(files) > 15000:
            log(f"[warn] {len(files)} files in one batch need ~{len(files) ** 2 * 8 / 1e9:.1f} GB "
                f"for the distance matrix; consider splitting the batch.")

        phase = "construction" if kb.is_empty() else "production"
        engine = SeqEngine(self.workers, self.cfg.seq_eps)
        try:
            batch_id = kb.new_batch(phase, source)
            report = self._process(batch_id, phase, files, engine)
            report["n_diffs"] = engine.calls
            report["seconds"] = round(time.perf_counter() - t0, 3)
            kb.finish_batch(batch_id, **{k: report[k] for k in (
                "n_files", "n_content_clusters", "n_batch_clusters", "n_recurrent", "n_new",
                "n_diffs", "n_alert_files", "seconds")})
            kb.commit()
        except BaseException:
            kb.rollback()                 # a failed day leaves the knowledge base untouched
            raise
        return report

    # ==========================================================================
    def _process(self, batch_id, phase, files, engine):
        cfg, kb, log = self.cfg, self.kb, self.log
        m = len(files)
        texts = {f"b:{i}": f[1] for i, f in enumerate(files)}          # ordered lines
        line_of = [{event_id(ln): ln for ln in dict.fromkeys(f[1])} for f in files]
        seqs = [np.array(sorted(d), dtype=np.int64) for d in line_of]  # event sets

        # ---- 2. weights -----------------------------------------------------------
        df_batch = Counter()
        for s in seqs:
            df_batch.update(s.tolist())
        known = kb.clusters()
        all_eids = sorted(set(df_batch) | {int(e) for k in known for e in k[2]})
        stats = kb.event_stats(all_eids)
        col_of = {e: i for i, e in enumerate(all_eids)}
        df = np.array([stats.get(e, (0, False))[0] + df_batch.get(e, 0) for e in all_eids], float)
        if phase == "construction":
            base = np.ones(len(all_eids), dtype=bool)
        else:
            base = np.array([stats.get(e, (0, False))[1] for e in all_eids], dtype=bool)
        w = event_weights(df, kb.n_sequences + m, base, cfg.contrast)
        w[df < cfg.min_df] = 0.0                       # one-off events carry no similarity

        # ---- 3. Stage 1: content clusters --------------------------------------------
        X, x_empty = build_matrix(seqs, col_of, w)
        D = 1.0 - cosine_similarity(X, X, x_empty, x_empty)
        np.fill_diagonal(D, 0.0)
        content = complete_linkage(D, cfg.theta)

        # ---- 4. Stage 2: split by order ----------------------------------------------
        if cfg.order_aware:
            groups = order_split(content, D, texts, engine, cfg.seq_eps)
        else:
            groups = []
            for g in content:
                r = representative(g, D)
                groups.append((g, r, {i: None for i in g}))
        log(f"Batch {batch_id} ({phase}): {m} files -> {len(content)} content cluster(s) "
            f"-> {len(groups)} ordered cluster(s)")

        # ---- 5. match against the knowledge base -------------------------------------
        match = [None] * len(groups)
        if known:
            R, r_empty = build_matrix([k[2] for k in known], col_of, w)
            reps = [r for _, r, _ in groups]
            S = cosine_similarity(X[reps], R, x_empty[reps], r_empty)
            cands = []
            for gi in range(len(groups)):
                order = np.argsort(-S[gi], kind="stable")[:cfg.max_candidates]
                cands.append([int(k) for k in order if 1.0 - S[gi, k] <= cfg.theta])
            if cfg.order_aware:
                cids = sorted({known[k][0] for c in cands for k in c})
                for cid, lines in kb.rep_texts(cids).items():
                    texts[f"k:{cid}"] = lines
                engine.compute([(f"b:{reps[gi]}", f"k:{known[k][0]}")
                                for gi, c in enumerate(cands) for k in c], texts)
            for gi, c in enumerate(cands):
                best = None
                for k in c:
                    cid, cos_d = known[k][0], float(1.0 - S[gi, k])
                    if cfg.order_aware:
                        sd = engine.get(f"b:{reps[gi]}", f"k:{cid}")
                        if sd > cfg.seq_eps:
                            continue
                        key = (sd, cos_d)
                    else:
                        sd, key = None, (cos_d,)
                    if best is None or key < best[0]:
                        best = (key, cid, cos_d, sd, known[k][3])
                if best:
                    match[gi] = best[1:]

        # ---- 6. store clusters and files ---------------------------------------------
        rows, out, final_cid = [], [], {}
        for gi, (members, r, d_of) in enumerate(groups):
            rep_path = files[r][0]
            if match[gi]:
                cid, cos_d, sd, note = match[gi]
                status = "recurrent"
            else:
                cid = kb.add_cluster(batch_id, rep_path, seqs[r], files[r][1])
                cos_d, sd, note, status = 0.0, 0.0 if cfg.order_aware else None, "", "new"
            out.append({"cluster_id": cid, "status": status, "size": len(members),
                        "representative": rep_path, "cos_dist": round(cos_d, 4),
                        "seq_dist": None if sd is None else round(sd, 4), "note": note,
                        "alert_files": 0})
            for i in members:
                final_cid[i] = (cid, gi, status)
                rows.append((files[i][0], files[i][2], batch_id, cid,
                             round(float(D[i, r]), 6), d_of.get(i), len(files[i][1])))
        kb.insert_files(rows)

        # ---- 7. line check: new / unusual lines in every file (production only) --------
        lines_report, per_file, flagged = [], [], {}
        if phase == "production":
            rx = compile_keywords(cfg.alert_keywords)
            seen_before = {e for e, (d, _) in stats.items() if d > 0}
            seen_in = kb.cluster_event_sets(sorted({c for c, _, st in final_cid.values()
                                                     if st == "recurrent"}))
            alert_rows = []
            for i, (cid, gi, status) in sorted(final_cid.items()):
                alerts = file_alerts(line_of[i], seen_before, seen_in.get(cid), rx,
                                     cfg.max_alert_lines)
                kw = {ln for _, ln in alerts if rx.search(ln)}
                flagged[i] = {e for e, ln in line_of[i].items() if ln in kw}
                if alerts:
                    per_file.append((files[i][0], cid, alerts))
                    out[gi]["alert_files"] += 1
                    alert_rows.extend((batch_id, files[i][0], cid, k, ln) for k, ln in alerts)
            kb.insert_alerts(alert_rows)
            lines_report = summarise(per_file, rx)
        kb.add_event_counts(df_batch, phase == "construction", m)
        # A keyword line that was reported (e.g. an error) is NOT added to the cluster's
        # known lines, so the same error keeps being reported when it appears again.
        per_cluster = Counter()
        for i, (cid, _, _) in final_cid.items():
            skip = flagged.get(i, set())
            per_cluster.update((cid, int(e)) for e in seqs[i] if int(e) not in skip)
        kb.add_cluster_events(per_cluster)

        n_rec = sum(c["status"] == "recurrent" for c in out)
        return {"batch_id": batch_id, "phase": phase, "n_files": m,
                "n_content_clusters": len(content), "n_batch_clusters": len(groups),
                "n_recurrent": n_rec, "n_new": len(groups) - n_rec, "clusters": out,
                "n_alert_files": len(per_file), "lines": lines_report}

    # ==========================================================================
    def label(self, cluster_id, note):
        return self.kb.set_note(cluster_id, note)

    def alerts(self, batch_id=None):
        """Alerts of one batch (default: the last one): [(path, cluster_id, kind, line)]."""
        if batch_id is None:
            batch_id = self.kb.last_batch_id()
        return batch_id, [(p, c, k, ln) for _, p, c, k, ln in self.kb.alerts(batch_id)]

    def summary(self):
        alerts = {}
        for b, path, _, kind, line in self.kb.alerts():
            alerts.setdefault((path, b), []).append({"kind": kind, "line": line})
        members = {}
        for path, batch, cid, cos_d, seq_d in self.kb.files():
            members.setdefault(cid, []).append(
                {"path": path, "batch": batch, "cos_dist": cos_d, "seq_dist": seq_d,
                 "alerts": alerts.get((path, batch), [])})
        created = self.kb.created_batch()
        clusters = {}
        for cid, rep, _, note in self.kb.clusters():
            ms = members.get(cid, [])
            clusters[cid] = {"size": len(ms), "created_batch": created[cid],
                             "representative": rep, "note": note, "files": ms}
        return {"config": self.cfg.to_dict(), "n_files_seen": self.kb.n_sequences,
                "batches": self.kb.batches(), "clusters": clusters}

    def export(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.summary(), f, indent=2)

    def close(self):
        self.kb.close()
