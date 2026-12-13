"""
diff_vector.py
==============
Statistics of one patience diff.

    NED = (deleted + inserted + moved) / (|A| + |B| + deleted + inserted + moved)

0.0 = identical, 0.5 = nothing in common. A moved line costs 1, a changed line 2.
"""

from dataclasses import dataclass, asdict


@dataclass
class DiffVector:
    similarity_ratio: float = 1.0
    deletion_ratio:   float = 0.0
    insertion_ratio:  float = 0.0
    churn_ratio:      float = 0.0
    move_ratio:       float = 0.0
    overall_distance: float = 0.0

    @classmethod
    def from_counts(cls, unchanged, deleted, inserted, moved, n_a, n_b):
        total = n_a + n_b
        if total == 0:
            return cls()
        edit = deleted + inserted + moved
        return cls(2 * unchanged / total,
                   deleted / n_a if n_a else 0.0,
                   inserted / n_b if n_b else 0.0,
                   (deleted + inserted) / total,
                   2 * moved / total,
                   round(edit / (total + edit), 6))

    def to_dict(self):
        return asdict(self)
