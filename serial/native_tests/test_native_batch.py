"""Run only after native release build. No skip/fallback if executable is missing."""
import json
from itertools import combinations
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from rc13.batch import run_file
from rc13.native import run_native, NATIVE
from rc13.reference import graph_reference_batch, brute_force
from rc13.verify import cases

def extended_cases():
    rng = random.Random(13002)
    for n in range(21,31):
        possible=list(combinations(range(n),2))
        bipartite=[(a,b) for a,b in possible if a%2 != b%2 and rng.random()<.6]
        tripartite=[(a,b) for a,b in possible if a%3 != b%3 and rng.random()<.6]
        k4=[(a,b) for a,b in combinations([0,1,2,n-1],2)]
        for edges in ([],[(0,n-1)],bipartite,tripartite,k4):
            for k in (0,1,3,n-2,n):
                yield n,edges,k,1_000_000
        yield n,[(0,n-1)],n,0
        yield n,[(0,n-1)],n,1
        yield n,[(0,n-1)],n,2
        yield n,[(0,n-1)],n,3

def batch_rows(jobs):
    with tempfile.TemporaryDirectory() as td:
        src,dst=Path(td)/"input.jsonl",Path(td)/"output.jsonl"
        src.write_text("".join(json.dumps(j)+"\n" for j in jobs),encoding="utf-8")
        summary=run_file(src,dst)
        rows=[json.loads(line) for line in dst.read_text(encoding="utf-8").splitlines()]
        if len(rows)!=len(jobs) or summary["jobs"]!=len(jobs):
            raise AssertionError("batch count mismatch")
        return rows

def make_jobs(cases_):
    return [{"id": f"job-{i}", "n":n,"edges":edges,"k":k,"budget":b} for i,(n,edges,k,b) in enumerate(cases_)]

class NativeBatchTests(unittest.TestCase):
    def test_legacy_exact_equivalence(self):
        inputs=list(cases())
        inputs.extend((5,[(0,1),(0,2),(1,2),(3,4)],k,b) for k in range(6) for b in (0,1,2,3,10))
        jobs=make_jobs(inputs)
        rows=batch_rows(jobs)
        for j,r in zip(jobs,rows):
            old=run_native(j["n"],j["edges"],j["k"],j["budget"])
            self.assertEqual(r,{"id":j["id"],**{key:old[key] for key in ("status","witness","nodes")}},j)
        print("Legacy exact batch comparisons:",len(jobs),flush=True)

    def test_extended_independent_oracle(self):
        jobs=make_jobs(extended_cases())
        rows=batch_rows(jobs)
        for j,r in zip(jobs,rows):
            n,edges,k,b=(j[key] for key in ("n","edges","k","budget"))
            g=graph_reference_batch(n,edges,k,b)
            self.assertEqual(r["id"],j["id"])
            self.assertLessEqual(r["nodes"],b)
            if not g["k4_free"]:
                self.assertEqual((r["status"],r["witness"],r["nodes"]),("NOT_APPLICABLE",None,0))
            elif b<3:
                self.assertEqual((r["status"],r["witness"],r["nodes"]),("HOLD_BUDGET",None,b))
            else:
                w=brute_force(n,g["maximal_23"],k)
                if w is None:
                    self.assertEqual((r["status"],r["witness"]),("EXHAUSTED",None),j)
                else:
                    self.assertEqual(r["status"],"FOUND",j)
                    v=r["witness"]
                    self.assertEqual(v.bit_count(),k)
                    self.assertLess(v,1<<n)
                    self.assertTrue(all(v&e!=e for e in g["maximal_23"]),j)
        self.assertEqual(rows,batch_rows(jobs))
        print("Extended independent comparisons:",len(jobs),flush=True)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as td:
            dst=Path(td)/"results.jsonl"
            p=subprocess.run([sys.executable,"-m","rc13","run","--input","fixtures/jobs.jsonl","--output",str(dst),"--threads","1"],capture_output=True,text=True,timeout=30)
            self.assertEqual(p.returncode,0,p.stderr)
            rows=[json.loads(x) for x in dst.read_text().splitlines()]
            self.assertEqual([x["status"] for x in rows],["FOUND","FOUND","EXHAUSTED","HOLD_BUDGET","NOT_APPLICABLE"])
            self.assertEqual(rows[1]["witness"],(1<<30)-1)

    def test_empty_and_invalid_wire(self):
        self.assertEqual(batch_rows([]),[])
        for wire in ("bad\n", "RC13_BATCH_V1\n31 1 1 0\n","RC13_BATCH_V1\n30 2 1 1 0 30\n"):
            p=subprocess.run([str(NATIVE),"--batch"],input=wire,text=True,capture_output=True,timeout=10)
            self.assertNotEqual(p.returncode,0)
