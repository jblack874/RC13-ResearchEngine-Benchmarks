"""Fail-closed Python-to-Rust executable boundary; no implicit Python fallback."""
import json
import os
from pathlib import Path
import subprocess
from .reference import validate

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "target" / "release" / ("rc13-kernel.exe" if os.name == "nt" else "rc13-kernel")

def run_native(n, edges, k, budget=100_000):
    pairs = validate(n, edges, k, budget)
    if not NATIVE.is_file():
        raise RuntimeError("Rust executable missing. Run python start.py")
    message = "RC13_GRAPH_V1\n{} {} {} {}\n{}\n".format(
        n,k,budget,len(pairs),"\n".join(f"{a} {b}" for a,b in pairs))
    result = subprocess.run([str(NATIVE)], input=message, text=True,
                            capture_output=True, timeout=20, check=False)
    if result.returncode:
        raise RuntimeError(f"Rust exited {result.returncode}: {result.stderr.strip()}")
    ans = json.loads(result.stdout)
    if ans.get("schema") != "rc13.graph.v1" or ans.get("backend") != "rust":
        raise RuntimeError("Unexpected Rust protocol")
    return ans
