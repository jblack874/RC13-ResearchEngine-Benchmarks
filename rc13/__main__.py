import sys
if __name__=="__main__" and sys.argv[1:2]==["run"]:
    # Before the other imports, which "run" does not need.
    from .batch import main as run_main
    sys.exit(run_main(sys.argv[2:]))
import argparse,json
from pathlib import Path
from .native import run_native
from .reference import graph_reference,brute_force
from .verify import run_gate

def main():
    p=argparse.ArgumentParser(description="RC13 development-only exact graph engine")
    p.add_argument("command",choices=["demo","verify","reference"],help="or: run --input F --output F --threads N")
    p.add_argument("--input",type=Path,help="fresh synthetic JSON fixture for demo/reference")
    a=p.parse_args()
    n,edges,k=5,[(0,1),(0,2),(1,2),(3,4)],3
    budget=100_000
    if a.input:
        if a.command=="verify": p.error("--input is for demo/reference only")
        if a.input.stat().st_size>8192: p.error("input too large")
        fixture=json.loads(a.input.read_text(encoding="utf-8"))
        n,edges,k=fixture["n"],fixture["edges"],fixture["k"]
        budget=fixture.get("budget",100_000)
    if a.command=="verify":
        r=run_gate()
    elif a.command=="reference":
        r=graph_reference(n,edges,k,budget)
        r.update(backend="python_reference_only",witness=brute_force(n,r["maximal_23"],k) if r["k4_free"] else None)
    else:
        r=run_native(n,edges,k,budget)
    print(json.dumps(r,indent=2))
if __name__=="__main__":
    main()
