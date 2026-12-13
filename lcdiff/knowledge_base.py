"""
knowledge_base.py
=================
The LogCluster knowledge base (paper Sec 3.5) in one SQLite file. It is the ONLY thing
kept between days.

  meta      config + number of files seen (N, for IDF)
  events    event id -> document frequency n_t (for IDF), baseline flag (for contrast)
  clusters  per known cluster: representative path, its event-id set (Stage 1),
            its normalised lines in order (Stage 2), and a note / mitigation
  files     every ingested file -> cluster, with its distances to the representative
  cluster_events  cluster id -> every event ever seen in a file of that cluster (+count),
            used to decide whether a line is UNUSUAL for a cluster
  alerts    per file: lines never seen before (NEW) or unusual for its cluster (UNUSUAL)
  batches   one row per run (statistics)

Earlier files are never read again: only representatives and event counts are.
"""

import json
import os
import sqlite3
import zlib
from datetime import datetime

import numpy as np

from .config import Config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS events(eid INTEGER PRIMARY KEY, df INTEGER, baseline INTEGER);
CREATE TABLE IF NOT EXISTS clusters(
    cluster_id INTEGER PRIMARY KEY AUTOINCREMENT, created_batch INT,
    rep_path TEXT, rep_events BLOB, rep_text BLOB, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS files(
    file_id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT, chash TEXT, batch_id INT,
    cluster_id INT, cos_dist REAL, seq_dist REAL, n_lines INT);
CREATE INDEX IF NOT EXISTS ix_files_path ON files(path);
CREATE INDEX IF NOT EXISTS ix_files_cluster ON files(cluster_id);
CREATE TABLE IF NOT EXISTS batches(
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT, phase TEXT, source TEXT,
    n_files INT, n_content_clusters INT, n_batch_clusters INT, n_recurrent INT,
    n_new INT, n_diffs INT, n_alert_files INT, seconds REAL);
CREATE TABLE IF NOT EXISTS cluster_events(
    cluster_id INT, eid INTEGER, n INT, PRIMARY KEY(cluster_id, eid));
CREATE TABLE IF NOT EXISTS alerts(
    batch_id INT, path TEXT, cluster_id INT, kind TEXT, line TEXT);
CREATE INDEX IF NOT EXISTS ix_alerts_batch ON alerts(batch_id);
"""

SCHEMA_VERSION = 5


def _chunks(seq, n=900):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _pack_text(lines):
    return zlib.compress("\n".join(lines).encode("utf-8"), 6)


def _unpack_text(blob):
    t = zlib.decompress(blob).decode("utf-8")
    return t.split("\n") if t else []


class KnowledgeBase:
    def __init__(self, kb_dir):
        os.makedirs(kb_dir, exist_ok=True)
        self.conn = sqlite3.connect(os.path.join(kb_dir, "knowledge_base.db"))
        self.conn.executescript(_SCHEMA)
        version = self._get("schema_version")
        if version is None:
            if self.conn.execute("SELECT 1 FROM batches LIMIT 1").fetchone():
                raise SystemExit(f"[ERROR] {kb_dir} was created by an older version of this tool. "
                                 f"Delete it (rm -rf {kb_dir}) and run `add` again.")
            self._set("schema_version", SCHEMA_VERSION)
        self.conn.commit()

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()

    # ---- meta ----------------------------------------------------------------
    def _get(self, key, default=None):
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def _set(self, key, value):
        self.conn.execute("INSERT OR REPLACE INTO meta VALUES(?, ?)", (key, json.dumps(value)))

    def load_config(self):
        d = self._get("config")
        return Config.from_dict(d) if d else None

    def save_config(self, cfg):
        self._set("config", cfg.to_dict())
        self.conn.commit()

    @property
    def n_sequences(self):
        return self._get("n_sequences", 0)

    def is_empty(self):
        return self.conn.execute("SELECT 1 FROM clusters LIMIT 1").fetchone() is None

    # ---- events --------------------------------------------------------------
    def event_stats(self, eids):
        """{eid: (df, in_baseline)} for the eids already known."""
        out = {}
        for ch in _chunks(eids):
            q = f"SELECT eid, df, baseline FROM events WHERE eid IN ({','.join('?' * len(ch))})"
            for e, df, base in self.conn.execute(q, ch):
                out[e] = (df, bool(base))
        return out

    def add_event_counts(self, df_batch, baseline, n_new_files):
        self.conn.executemany(
            """INSERT INTO events(eid, df, baseline) VALUES(?, ?, ?)
               ON CONFLICT(eid) DO UPDATE SET df = df + excluded.df""",
            [(int(e), int(c), int(baseline)) for e, c in df_batch.items()])
        self._set("n_sequences", self.n_sequences + n_new_files)

    # ---- clusters ------------------------------------------------------------
    def clusters(self):
        """[(cluster_id, rep_path, rep_event_ids, note)]"""
        rows = self.conn.execute(
            "SELECT cluster_id, rep_path, rep_events, note FROM clusters ORDER BY cluster_id")
        return [(c, p, np.frombuffer(e, dtype=np.int64), n or "") for c, p, e, n in rows]

    def rep_texts(self, cluster_ids):
        out = {}
        for ch in _chunks(cluster_ids):
            q = f"SELECT cluster_id, rep_text FROM clusters WHERE cluster_id IN ({','.join('?' * len(ch))})"
            for cid, blob in self.conn.execute(q, ch):
                out[cid] = _unpack_text(blob)
        return out

    def add_cluster(self, batch_id, rep_path, rep_eids, rep_lines):
        return self.conn.execute(
            "INSERT INTO clusters(created_batch, rep_path, rep_events, rep_text) VALUES(?,?,?,?)",
            (batch_id, rep_path, np.asarray(rep_eids, dtype=np.int64).tobytes(),
             _pack_text(rep_lines))).lastrowid

    def set_note(self, cluster_id, note):
        cur = self.conn.execute("UPDATE clusters SET note=? WHERE cluster_id=?", (note, cluster_id))
        self.conn.commit()
        return cur.rowcount > 0

    def created_batch(self):
        return dict(self.conn.execute("SELECT cluster_id, created_batch FROM clusters"))

    # ---- files / batches -----------------------------------------------------
    def known(self, path, chash):
        return self.conn.execute("SELECT 1 FROM files WHERE path=? AND chash=? LIMIT 1",
                                 (path, chash)).fetchone() is not None

    def insert_files(self, rows):
        """rows: (path, chash, batch_id, cluster_id, cos_dist, seq_dist, n_lines)"""
        self.conn.executemany(
            """INSERT INTO files(path, chash, batch_id, cluster_id, cos_dist, seq_dist, n_lines)
               VALUES(?,?,?,?,?,?,?)""", rows)

    def files(self):
        return self.conn.execute(
            "SELECT path, batch_id, cluster_id, cos_dist, seq_dist FROM files ORDER BY file_id"
        ).fetchall()

    def add_cluster_events(self, counts):
        """counts: {(cluster_id, eid): number of files}"""
        self.conn.executemany(
            """INSERT INTO cluster_events(cluster_id, eid, n) VALUES(?, ?, ?)
               ON CONFLICT(cluster_id, eid) DO UPDATE SET n = n + excluded.n""",
            [(int(c), int(e), int(n)) for (c, e), n in counts.items()])

    def cluster_event_sets(self, cluster_ids):
        """{cluster_id: set of event ids seen in that cluster}"""
        out = {c: set() for c in cluster_ids}
        for ch in _chunks(cluster_ids):
            q = f"SELECT cluster_id, eid FROM cluster_events WHERE cluster_id IN ({','.join('?' * len(ch))})"
            for c, e in self.conn.execute(q, ch):
                out[c].add(e)
        return out

    def insert_alerts(self, rows):
        """rows: (batch_id, path, cluster_id, kind, line)"""
        self.conn.executemany("INSERT INTO alerts VALUES(?,?,?,?,?)", rows)

    def alerts(self, batch_id=None):
        """[(batch_id, path, cluster_id, kind, line)], all batches or one."""
        q = "SELECT batch_id, path, cluster_id, kind, line FROM alerts"
        args = ()
        if batch_id is not None:
            q += " WHERE batch_id=?"
            args = (batch_id,)
        return self.conn.execute(q + " ORDER BY rowid", args).fetchall()

    def last_batch_id(self):
        row = self.conn.execute("SELECT MAX(batch_id) FROM batches").fetchone()
        return row[0]

    def new_batch(self, phase, source):
        return self.conn.execute("INSERT INTO batches(created, phase, source) VALUES(?,?,?)",
                                 (datetime.now().isoformat(timespec="seconds"), phase, source)
                                 ).lastrowid

    def finish_batch(self, batch_id, **stats):
        cols = ", ".join(f"{k}=?" for k in stats)
        self.conn.execute(f"UPDATE batches SET {cols} WHERE batch_id=?", (*stats.values(), batch_id))

    def batches(self):
        cur = self.conn.execute("SELECT * FROM batches ORDER BY batch_id")
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]
