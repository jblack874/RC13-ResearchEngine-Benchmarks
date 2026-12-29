"""Python-only adapter/validation tests; simulated native replies are explicit."""
import json
from pathlib import Path
import tempfile
import unittest
from rc13.batch import read_job, run_file, check_result
from rc13.reference import graph_reference_batch, graph_reference, validate, brute_force

def job(ident="A", n=30, edges=None, k=1, budget=10):
    return {"id":ident, "n":n, "edges":[] if edges is None else edges, "k":k, "budget":budget}

class BatchAdapterTests(unittest.TestCase):
    def test_order_ids_one_launch(self):
        jobs = [job("☃\n\""), job(8), job({"nested": [1, None]}), job(8)]
        with tempfile.TemporaryDirectory() as td:
            src, dst = Path(td)/"jobs.jsonl", Path(td)/"results.jsonl"
            src.write_text("".join(json.dumps(j)+"\n" for j in jobs), encoding="utf-8")
            calls = []
            def fake(argv, stdin, stdout):
                calls.append(argv)
                self.assertEqual(stdin.read(), b"RC13_BATCH_V1\n"+b"30 1 10 0\n"*4)
                stdout.write(b'{"status":"FOUND","witness":1,"nodes":1}\n'*4)
                return ""
            self.assertEqual(run_file(src,dst,launcher=fake)["jobs"],4)
            self.assertEqual(len(calls),1)
            self.assertEqual(calls[0][-1],"--batch")
            rows=[json.loads(s) for s in dst.read_text().splitlines()]
            self.assertEqual([r["id"] for r in rows],[j["id"] for j in jobs])
            self.assertEqual(set(rows[0]),{"id","status","witness","nodes"})

    def test_bad_input_and_atomic_output(self):
        bad = [job(n=31),job(n=True),job(k=31),job(budget=1000001),
               job(budget=-1),job(edges=[[0,30]]),job(edges=[[1,0]]),
               job(edges=[[0,1],[0,1]]),job(edges=None,k=False),
               {**job(),"edges":{}}, {**job(),"extra":1}]
        with tempfile.TemporaryDirectory() as td:
            src, dst = Path(td)/"in", Path(td)/"out"
            dst.write_text("prior")
            for j in bad:
                src.write_text(json.dumps(j)+"\n")
                with self.assertRaises(ValueError):
                    run_file(src,dst,launcher=lambda *a:self.fail("unexpected launch"))
                self.assertEqual(dst.read_text(),"prior")
            src.write_text(json.dumps(job())+"\n")
            for reply in [b"", b'{"status":"BOGUS","witness":null,"nodes":0}\n',
                          b'{"status":"FOUND","witness":1,"nodes":1}\n'*2]:
                def fake(argv,stdin,stdout):
                    stdout.write(reply)
                    return ""
                with self.assertRaises(RuntimeError):
                    run_file(src,dst,launcher=fake)
                self.assertEqual(dst.read_text(),"prior")
            with self.assertRaises(ValueError):
                run_file(src,src,launcher=lambda *a:None)
            with self.assertRaises(ValueError):
                run_file(src,dst,threads=4,launcher=lambda *a:None)

    def test_json_validation(self):
        for line in ['{"id":1,"id":2}', '{"id":NaN}', '', '[]']:
            with self.assertRaises(ValueError):
                read_job(line)

    def test_bounds_and_reference(self):
        with self.assertRaises(ValueError):
            validate(21, [], 1, 1)
        with self.assertRaises(ValueError):
            graph_reference(21, [])
        r=graph_reference_batch(30,[(0,29)],29)
        self.assertEqual(r["maximal_23"],[1+(1<<29)])
        self.assertIsNotNone(brute_force(30,r["maximal_23"],29))
        self.assertIsNone(brute_force(30,r["maximal_23"],30))
        with self.assertRaises(ValueError):
            graph_reference_batch(31, [])

    def test_result_contract(self):
        for status,witness,nodes in [
            ("FOUND",0,1),("FOUND",1,0),("FOUND",1<<30,1),
            ("HOLD_BUDGET",None,9),("NOT_APPLICABLE",None,1),
            ("EXHAUSTED",None,0),("EXHAUSTED",1,1),("FOUND",True,1)]:
            with self.assertRaises(RuntimeError):
                check_result({"status":status,"witness":witness,"nodes":nodes},30,1,10)
