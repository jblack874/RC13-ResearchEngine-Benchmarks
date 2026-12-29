"""One native process per JSONL file; bounded RAM, atomic output, no fallback."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
from .native import NATIVE
from .reference import _validate

FIELDS = {"id", "n", "edges", "k", "budget"}
STATUSES = {"FOUND", "EXHAUSTED", "HOLD_BUDGET", "NOT_APPLICABLE"}

def _no_constant(value):
    raise ValueError(f"invalid JSON constant {value}")

def _unique_object(items):
    out = {}
    for key, value in items:
        if key in out:
            raise ValueError(f"duplicate JSON key {key}")
        out[key] = value
    return out

def read_job(line):
    job = json.loads(line, parse_constant=_no_constant, object_pairs_hook=_unique_object)
    if not isinstance(job, dict) or set(job) != FIELDS:
        raise ValueError("job requires exactly id, n, edges, k, budget")
    if not isinstance(job["edges"], list):
        raise ValueError("edges must be an array")
    edges = _validate(job["n"], job["edges"], job["k"], job["budget"], 30)
    return job, edges

def encode_job(job, edges):
    fields = [job["n"], job["k"], job["budget"], len(edges)]
    for a, b in edges:
        fields.extend((a, b))
    return " ".join(map(str, fields)) + "\n"

def check_result(result, n, k, budget):
    if not isinstance(result, dict) or set(result) != {"status", "witness", "nodes"}:
        raise RuntimeError("unexpected native result shape")
    status, witness, nodes = result["status"], result["witness"], result["nodes"]
    if status not in STATUSES or type(nodes) is not int or not 0 <= nodes <= budget:
        raise RuntimeError("invalid native result status or node count")
    if status == "FOUND":
        if type(witness) is not int or not 0 <= witness < (1 << n) or witness.bit_count() != k or nodes == 0:
            raise RuntimeError("invalid native witness")
    elif witness is not None:
        raise RuntimeError("unexpected witness")
    if status == "NOT_APPLICABLE" and nodes != 0:
        raise RuntimeError("invalid NOT_APPLICABLE node count")
    if status == "HOLD_BUDGET" and nodes != budget:
        raise RuntimeError("invalid HOLD_BUDGET node count")
    if status == "EXHAUSTED" and nodes == 0:
        raise RuntimeError("invalid EXHAUSTED node count")

def _launch(argv, stdin, stdout):
    completed = subprocess.run(argv, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE, check=False)
    if completed.returncode:
        raise RuntimeError(f"Rust exited {completed.returncode}: {completed.stderr.decode(errors='replace').strip()}")
    return completed.stderr.decode("utf-8")

def run_file(input_path, output_path, threads=1, *, profile=False, launcher=None):
    if type(threads) is not int or threads != 1:
        raise ValueError("Delivery 1 supports --threads 1 only; parallelism follows profiling")
    input_path, output_path = Path(input_path), Path(output_path)
    if input_path.resolve() == output_path.resolve() or (output_path.exists() and os.path.samefile(input_path, output_path)):
        raise ValueError("input and output must be different files")
    if launcher is None:
        if not NATIVE.is_file():
            raise RuntimeError("Rust executable missing. Run python start.py")
        launcher = _launch
    count = 0
    # Spool protocol and opaque IDs separately rather than keeping all jobs/results
    # in RAM or blocking on a full subprocess pipe. TemporaryFile also works on Windows.
    with tempfile.TemporaryFile(mode="w+b") as wire, tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as ids, tempfile.TemporaryFile(mode="w+b") as native_out:
        wire.write(b"RC13_BATCH_V1\n")
        with input_path.open(encoding="utf-8") as src:
            for count, line in enumerate(src, 1):
                try:
                    job, edges = read_job(line)
                    wire.write(encode_job(job, edges).encode("ascii"))
                    ids.write(json.dumps([job["id"],job["n"],job["k"],job["budget"]], ensure_ascii=True, allow_nan=False)+"\n")
                except (ValueError, TypeError) as e:
                    raise ValueError(f"input line {count}: {e}") from e
        wire.seek(0)
        stderr = launcher([str(NATIVE), "--profile-batch" if profile else "--batch"], wire, native_out)
        ids.seek(0)
        native_out.seek(0)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=output_path.parent, prefix=".rc13-", suffix=".tmp", delete=False) as dst:
                tmp = Path(dst.name)
                for idx, entry in enumerate(ids, 1):
                    ident, n, k, budget = json.loads(entry)
                    line = native_out.readline()
                    if not line:
                        raise RuntimeError(f"missing native result at line {idx}")
                    result = json.loads(line)
                    check_result(result, n, k, budget)
                    dst.write(json.dumps({"id":ident, **result}, ensure_ascii=True, allow_nan=False, separators=(",",":"))+"\n")
                if native_out.readline():
                    raise RuntimeError("extra native results")
            os.replace(tmp, output_path)
        finally:
            if tmp is not None and tmp.exists():
                tmp.unlink()
    return {"jobs": count, "profile": json.loads(stderr) if profile else None}
