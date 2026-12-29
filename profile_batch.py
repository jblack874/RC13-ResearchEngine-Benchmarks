"""Delivery 1 measurement harness. Stdlib only; run after python start.py."""
import ctypes
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import tempfile
import time
from itertools import combinations
from rc13.batch import run_file
from rc13.native import NATIVE, run_native

def fixture():
    rng=random.Random(13003)
    old=[]
    new=[]
    for n in range(12,31):
        for family in (2,3):
            for density in (.3,.65):
                for k in (3,n//2,n-2):
                    edges=[(a,b) for a,b in combinations(range(n),2)
                           if a%family!=b%family and rng.random()<density]
                    target=old if n<=20 else new
                    target.append({"id":f"{n}-{family}-{density}-{k}","n":n,"edges":edges,"k":k,"budget":20_000})
    return old,old+new

def legacy(jobs,output,launcher=None):
    from rc13.batch import encode_job
    with output.open("w",encoding="utf-8") as out:
        for j in jobs:
            if launcher is None:
                r=run_native(j["n"],j["edges"],j["k"],j["budget"])
            else:
                with tempfile.TemporaryFile("w+b") as inp,tempfile.TemporaryFile("w+b") as ans:
                    payload="RC13_GRAPH_V1\n"+encode_job(j,sorted(map(tuple,j["edges"])))
                    inp.write(payload.encode("ascii"))
                    inp.seek(0)
                    launcher([str(NATIVE)],inp,ans)
                    ans.seek(0)
                    r=json.load(ans)
            out.write(json.dumps({"id":j["id"],**{name:r[name] for name in ("status","witness","nodes")}})+"\n")

class PeakMemory:
    """Linux process lifetime RSS; Windows sampled peak working-set counters."""
    def __init__(self):
        self.peak=None
        self.samples=0
        self.unobserved=0
        if os.name=="nt":
            from ctypes import wintypes
            class Counters(ctypes.Structure):
                _fields_=[("cb",wintypes.DWORD),("PageFaultCount",wintypes.DWORD)]+[
                    (key,ctypes.c_size_t) for key in ("PeakWorkingSetSize","WorkingSetSize","QuotaPeakPagedPoolUsage","QuotaPagedPoolUsage","QuotaPeakNonPagedPoolUsage","QuotaNonPagedPoolUsage","PagefileUsage","PeakPagefileUsage")]
            self.Counters=Counters
            self.get=ctypes.WinDLL("psapi",use_last_error=True).GetProcessMemoryInfo
            self.get.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
            self.get.restype=wintypes.BOOL
            k=ctypes.WinDLL("kernel32",use_last_error=True)
            k.GetCurrentProcess.restype=wintypes.HANDLE
            self.current=k.GetCurrentProcess

    def read(self, handle):
        c=self.Counters()
        c.cb=ctypes.sizeof(c)
        return c.PeakWorkingSetSize if self.get(handle,ctypes.byref(c),c.cb) else None

    def launch(self, argv, stdin, stdout):
        # Separate memory pass, not part of the reported benchmark wall time.
        with tempfile.TemporaryFile("w+b") as err:
            with subprocess.Popen(argv,stdin=stdin,stdout=stdout,stderr=err) as p:
                if os.name=="nt":
                    observed=False
                    while True:
                        # CPython Windows subprocess owns the handle throughout this scope.
                        v=self.read(int(p._handle))
                        if v is not None:
                            observed=True
                            self.samples+=1
                            self.peak=max(self.peak or 0,v)
                        if p.poll() is not None: break
                        time.sleep(.001)
                    if not observed: self.unobserved+=1
                rc=p.wait()
            err.seek(0)
            stderr=err.read().decode("utf-8",errors="replace")
            if rc: raise RuntimeError(f"native exit {rc}: {stderr}")
            return stderr

    def report(self):
        if os.name=="nt":
            return {"method":"Windows sampled PeakWorkingSetSize; separate pass; may miss final peak",
                    "native_peak_bytes_observed":self.peak,"python_peak_bytes":self.read(self.current()),
                    "native_samples":self.samples,"unsampled_processes":self.unobserved}
        if sys.platform.startswith("linux"):
            import resource
            return {"method":"Linux lifetime max RSS (largest individual child, not sum)",
                    "native_peak_bytes":resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss*1024,
                    "python_peak_bytes":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024}
        return {"method":"NOT RUN: platform peak memory measurement unsupported"}

def worker(mode,base):
    old,all_jobs=fixture()
    jobs=all_jobs if mode=="expanded" else old
    inp,out=base/f"{mode}.jsonl",base/f"{mode}.out"
    inp.write_text("".join(json.dumps(j)+"\n" for j in jobs),encoding="utf-8")
    def execute(launcher=None,profile=False):
        if mode=="legacy":
            legacy(jobs,out,launcher)
            return None
        return run_file(inp,out,profile=profile,launcher=launcher)["profile"]
    times=[]
    for _ in range(3):
        start=time.perf_counter()
        execute()
        times.append(time.perf_counter()-start)
    rows=[json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    peak=PeakMemory()
    execute(peak.launch)
    mem=peak.report()
    after=[json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    if rows!=after: raise RuntimeError("timed and memory pass result mismatch")
    profile=execute(profile=True) if mode!="legacy" else None
    if [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]!=rows:
        raise RuntimeError("profile result mismatch")
    counts={s:sum(r["status"]==s for r in rows) for s in ("FOUND","EXHAUSTED","HOLD_BUDGET","NOT_APPLICABLE")}
    report={"mode":mode,"jobs":len(jobs),"processes_per_batch":len(jobs) if mode=="legacy" else 1,
            "wall_seconds_runs":times,"wall_seconds_median":statistics.median(times),
            "nodes":sum(r["nodes"] for r in rows),"status_counts":counts,
            "memory":mem,"rust_profile":profile}
    print(json.dumps(report),flush=True)

def main():
    if len(sys.argv)==4 and sys.argv[1]=="--worker":
        worker(sys.argv[2],Path(sys.argv[3]))
        return
    if len(sys.argv)!=1: raise SystemExit("usage: python profile_batch.py")
    if not NATIVE.is_file(): raise SystemExit("Run python start.py first (native release executable missing)")
    with tempfile.TemporaryDirectory() as td:
        base=Path(td)
        reports=[]
        for mode in ("legacy","batch","expanded"):
            p=subprocess.run([sys.executable,str(Path(__file__).resolve()),"--worker",mode,td],check=True,capture_output=True,text=True)
            report=json.loads(p.stdout)
            reports.append(report)
            print(json.dumps(report,indent=2),flush=True)
        def rows(mode):
            return [json.loads(s) for s in (base/f"{mode}.out").read_text(encoding="utf-8").splitlines()]
        before,after=rows("legacy"),rows("batch")
        if before!=after or after!=rows("expanded")[:len(after)]:
            raise RuntimeError("benchmark equivalence gate FAILED")
        print("BENCHMARK EXACT EQUIVALENCE PASS")
        print("Serial batch speedup:",reports[0]["wall_seconds_median"]/reports[1]["wall_seconds_median"])
        print("Pruning: NOT RUN; threads >1: NOT RUN")

if __name__=="__main__": main()
