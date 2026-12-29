import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from rc13 import workloads
from rc13.batch import ENGINE

ROOT = Path(__file__).resolve().parents[1]
# An engine older than the Rust source is ignored: start.py runs these tests before it builds.
NATIVE = os.path.isfile(ENGINE) and os.path.getmtime(ENGINE) >= max(p.stat().st_mtime for p in (ROOT / "src").rglob("*.rs"))


class WorkloadTests(unittest.TestCase):
    def test_small_workload_bytes_are_fixed(self):
        want = json.loads((ROOT / "fixtures" / "workload_sha256.json").read_text())["W1_SMALL"]
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(workloads.write_workload("W1_SMALL", Path(d, "w")), (24000, want))

    def test_graphs_have_no_k4(self):
        from rc13.reference import graph_reference
        for n, edges in workloads.graphs(5, 40, 5, 14, (0.5, 1.0)):
            self.assertTrue(graph_reference(n, edges)["k4_free"])


@unittest.skipUnless(NATIVE or os.environ.get("RC13_REQUIRE_NATIVE"), "batch engine not built from this source yet")
class BatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="rc13 test ")  # a space in the path on purpose
        self.addCleanup(self.tmp.cleanup)
        self.src, self.dst = Path(self.tmp.name, "jobs.jsonl"), Path(self.tmp.name, "results.jsonl")

    def go(self, data, threads=1):
        self.src.write_bytes(data)
        return subprocess.run([sys.executable, "-m", "rc13", "run", "--input", str(self.src), "--output", str(self.dst),
                               "--threads", str(threads)], cwd=ROOT, capture_output=True, text=True, timeout=60)

    def answers(self):
        return [json.loads(x) for x in self.dst.read_text(encoding="utf-8").splitlines()]

    def test_meanings_order_and_ids(self):
        tri = [[0, 1], [0, 2], [1, 2], [3, 4]]
        k4 = [[0, 1], [0, 2], [0, 3], [1, 2], [1, 3], [2, 3]]
        jobs = [{"id": "z", "n": 5, "edges": tri, "k": 3, "budget": 100}, {"id": 7, "n": 5, "edges": tri, "k": 4, "budget": 100},
                {"id": "caf\u00e9 \"x\"", "n": 4, "edges": k4, "k": 1, "budget": 0}, {"id": "a", "n": 5, "edges": tri, "k": 3, "budget": 0},
                {"id": "e", "n": 0, "edges": [], "k": 0, "budget": 1}, {"id": "m", "n": 30, "edges": [], "k": 30, "budget": 1}]
        for ascii_only in (True, False):
            p = self.go("\n".join(json.dumps(j, ensure_ascii=ascii_only) for j in jobs).encode())
            self.assertEqual(p.returncode, 0, p.stderr)
            got = self.answers()
            self.assertEqual([a["id"] for a in got], [j["id"] for j in jobs])
            self.assertEqual([a["status"] for a in got], ["FOUND", "EXHAUSTED", "NOT_APPLICABLE", "HOLD_BUDGET", "FOUND", "FOUND"])
            self.assertEqual([a["witness"] for a in got][1:], [None, None, None, 0, 2**30 - 1])
            self.assertEqual([a["nodes"] for a in got][2:4], [0, 0])

    def test_windows_text_and_blank_lines(self):
        line = b'{"id":1,"n":2,"edges":[[0,1]],"k":2,"budget":9}'
        p = self.go(b"\xef\xbb\xbf" + line + b"\r\n\r\n" + line + b"\r\n")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual([a["status"] for a in self.answers()], ["EXHAUSTED"] * 2)

    def test_bad_line_stops_the_batch_and_writes_nothing(self):
        good = '{"id":1,"n":2,"edges":[],"k":1,"budget":9}\n'
        p = self.go((good * 5000 + '{"id":2,"n":31,"edges":[],"k":1,"budget":9}\n' + good).encode(), 4)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("line 5001", p.stderr)
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["jobs.jsonl"])

    def test_threads_give_identical_bytes_across_blocks(self):
        lines = "".join(workloads.job_line(i, n, e, k) for i, (n, e) in enumerate(workloads.graphs(3, 1500, 20, 30, (1.0,)))
                        for k in workloads.k_values(n)).encode()
        self.assertGreater(len(lines), 5 << 20)  # more than one read block
        out = []
        for t in (1, 3, 16):
            self.assertEqual(self.go(lines, t).returncode, 0)
            out.append(self.dst.read_bytes())
        self.assertEqual(out[0].count(b"\n"), 6000)
        self.assertTrue(out[0] == out[1] == out[2])

    def test_empty_file_and_bad_options(self):
        self.assertEqual(self.go(b"").returncode, 0)
        self.assertEqual(self.dst.read_bytes(), b"")
        self.assertNotEqual(self.go(b"", 0).returncode, 0)


if __name__ == "__main__":
    unittest.main()
