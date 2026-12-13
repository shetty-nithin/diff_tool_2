"""
Run from the project root:   python -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))

from lcdiff.normalization import normalize_line                     # noqa: E402
from lcdiff.sequence import seq_distance                            # noqa: E402
from lcdiff.vectorizer import event_weights                         # noqa: E402
from lcdiff.logcluster import LogCluster                            # noqa: E402
from lcdiff.novelty import compile_keywords, file_alerts            # noqa: E402
from make_synthetic import generate                                 # noqa: E402

QUIET = lambda *a: None


class TestBuildingBlocks(unittest.TestCase):
    def test_normalization_masks_volatile_tokens(self):
        a = normalize_line("[   12.345678] pid=4711 addr=0xdeadbeef Link UP")
        b = normalize_line("[    0.000100] pid=99 addr=0x00000001 Link UP")
        self.assertEqual(a, b)
        self.assertEqual(a, "[<time>] pid:<id> addr=<hex> link up")

    def test_seq_distance_order_and_repetition(self):
        A = ["e1", "e2", "e3", "e4"]
        self.assertEqual(seq_distance(A, A), 0.0)
        self.assertAlmostEqual(seq_distance(A, ["e3", "e4", "e1", "e2"]), 0.5)   # halves swapped
        self.assertAlmostEqual(seq_distance(A, A + ["e4", "e4"]), 1 - 8 / 10)     # repetition

    def test_seq_distance_matches_brute_force_lcs(self):
        import random

        def lcs(a, b):                                   # O(n*m) dynamic programming
            prev = [0] * (len(b) + 1)
            for x in a:
                cur = [0]
                for j, y in enumerate(b):
                    cur.append(prev[j] + 1 if x == y else max(prev[j + 1], cur[j]))
                prev = cur
            return prev[-1]

        r = random.Random(7)
        for _ in range(2000):
            a = [r.choice("abcd") for _ in range(r.randint(1, 14))]
            b = [r.choice("abcd") for _ in range(r.randint(1, 14))]
            exact = round(1 - 2 * lcs(a, b) / (len(a) + len(b)), 6)
            self.assertEqual(seq_distance(a, b), exact)
            got = seq_distance(a, b, 0.3)                   # bounded search
            if exact <= 0.3:
                self.assertEqual(got, exact)
            else:
                self.assertGreater(got, 0.3)

    def test_weights(self):
        w = event_weights(np.array([1000.0, 100.0, 1.0]), 1000, np.array([True] * 3), True)
        self.assertTrue(np.allclose(w, [0.25, 0.4545, 0.4995], atol=1e-3))


    def test_file_alerts(self):
        rx = compile_keywords("error|fatal")
        line_of = {1: "boot ok", 2: "error: crc", 3: "door open", 4: "fatal: zc"}
        seen_before = {1, 2, 4}                # 3 is new
        cluster_seen = {1, 2}                  # 4 seen elsewhere, not in this cluster
        self.assertEqual(file_alerts(line_of, seen_before, cluster_seen, rx, 100),
                         [("new", "door open"), ("unusual", "fatal: zc")])
        self.assertEqual(file_alerts(line_of, seen_before, None, rx, 100),   # new cluster
                         [("new", "door open")])


def _inject(path, out_path, at, line, times=1):
    with open(path) as f:
        lines = f.read().splitlines()
    with open(out_path, "w") as f:
        f.write("\n".join(lines[:at] + [line] * times + lines[at:]) + "\n")


class TestPipeline(unittest.TestCase):
    def test_incremental_and_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            d1, d2 = os.path.join(tmp, "d1"), os.path.join(tmp, "d2")
            generate(d1, ["A", "B", "As"], 15, 1)      # As: same events as A, other order
            generate(d2, ["A", "B", "C", "Ar"], 15, 2)  # Ar: A with a repeated loop
            lc = LogCluster(os.path.join(tmp, "kb"), 1, log=QUIET)
            r1 = lc.add_batch([os.path.join(d1, f) for f in os.listdir(d1)])
            self.assertEqual(r1["n_content_clusters"], 2)      # Stage 1 merges A and As
            self.assertEqual(r1["n_batch_clusters"], 3)        # Stage 2 separates them
            r2 = lc.add_batch([os.path.join(d2, f) for f in os.listdir(d2)])
            self.assertEqual(r2["n_recurrent"], 2)             # A, B
            self.assertEqual(r2["n_new"], 2)                   # C, Ar
            lc.close()


    def test_error_lines_are_reported(self):
        err = "[ 9.000001] pid=1 addr=0x0 ERROR: CRC mismatch on track circuit TC12"
        with tempfile.TemporaryDirectory() as tmp:
            d1, d2, d3 = (os.path.join(tmp, d) for d in ("d1", "d2", "d3"))
            generate(d1, ["A", "B"], 10, 1)             # 20 files, as on a real day 1
            generate(d2, ["A"], 5, 2)
            generate(d3, ["A"], 3, 3)
            _inject(os.path.join(d2, "A_2_000.log"), os.path.join(d2, "E1.log"), 120, err)
            _inject(os.path.join(d3, "A_3_000.log"), os.path.join(d3, "E2.log"), 50, err)
            lc = LogCluster(os.path.join(tmp, "kb"), 1, log=QUIET)
            lc.add_batch([os.path.join(d1, f) for f in os.listdir(d1)])
            r2 = lc.add_batch([os.path.join(d2, f) for f in os.listdir(d2)])
            self.assertEqual(r2["n_new"], 0)            # the error run joins the A cluster ...
            _, a2 = lc.alerts()
            self.assertIn(("new", "E1.log"),            # ... but its error line is reported
                          {(k, os.path.basename(p)) for p, _, k, ln in a2 if "crc mismatch" in ln})
            lc.add_batch([os.path.join(d3, f) for f in os.listdir(d3)])
            _, a3 = lc.alerts()                         # day 3: same error again
            self.assertIn(("unusual", "E2.log"),
                          {(k, os.path.basename(p)) for p, _, k, ln in a3 if "crc mismatch" in ln})
            lc.close()


if __name__ == "__main__":
    unittest.main()
