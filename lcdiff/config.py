"""
config.py
=========
Every tunable parameter in one place.

The config is saved inside the knowledge base on the first `add` and reused on every
later run, so day 1 and day 100 are processed with exactly the same rules.
"""

from dataclasses import dataclass, asdict, fields


@dataclass
class Config:
    # ---- Stage 1: LogCluster (paper Sec 3.2 - 3.5) -------------------------------
    theta: float = 0.5          # cosine-distance threshold (1 - cosine similarity).
                                # Used to cut the dendrogram AND to match the knowledge base.
                                # Paper: 0.5, results stable for 0.2 .. 0.8.
    contrast: bool = False      # False -> w(t) = sigmoid(IDF)        (default: no clean lab logs)
                                # True  -> w(t) = 0.5*sigmoid(IDF) + 0.5*contrast  (the paper;
                                #          only with a large, known-good first batch)
    min_df: int = 2             # extension: events seen in fewer files than this get weight 0.
                                # A one-off line cannot make two files similar; it only inflates
                                # the norm and pushes its file away from every other file.

    # ---- Stage 2: order (extension, not in the paper) ------------------------------
    order_aware: bool = True    # False = the paper exactly (event order ignored)
    seq_eps: float = 0.30       # max sequence distance 1 - 2*LCS/(|A|+|B|) for two files to
                                # count as the same ORDERED behaviour (0.30 ~ 70% of lines
                                # shared in the same order)
    max_candidates: int = 5     # knowledge-base clusters confirmed with an LCS check
                                # per new representative (the closest ones by cosine)

    # ---- Line check (extension) -----------------------------------------------------
    alert_keywords: str = r"error|fail|fatal|exception|timeout|abort|crash|panic|denied|lost|hang|corrupt"
                                # regex (case-insensitive). A line already seen before is
                                # reported as "unusual" only if it matches these keywords and
                                # was never seen before in the file's cluster.
    max_alert_lines: int = 100  # at most this many reported lines per file

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})
