"""RC13 Claude sprint: one command, about ten minutes, one audit ZIP.

  python sprint.py              new run
  python sprint.py --resume     continue the latest unfinished run
  python sprint.py --minutes 3  shorter run (less soak testing)

Failed gates stay failed. Gates that need them are BLOCKED; the rest still run.
"""
import argparse
import hashlib
import json
import os
import platform
import random
import shutil
import statistics
import subprocess
import sys
import time
import traceback
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
from rc13 import batch, workloads  # noqa: E402
from rc13.telemetry import Sampler, power_state  # noqa: E402

CORES = os.cpu_count() or 1
RESERVE = 25  # seconds kept for the last checks and the ZIP
MAX_RECORDED = 25  # failures listed per gate
SKIP = {".git", "target", "runs", "audit", "evidence", "__pycache__", ".venv", ".vscode"}
GATES = []  # (id, title, needs, function)


class GateFailure(Exception):
    pass


def gate(ident, title, *needs):
    def add(f):
        GATES.append((ident, title, needs, f))
        return f
    return add


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for part in iter(lambda: f.read(1 << 20), b""):
            h.update(part)
    return h.hexdigest()


def source_hashes():
    out = {}
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for name in sorted(files):
            p = Path(base, name)
            if p.suffix in (".py", ".rs", ".toml", ".lock", ".json", ".md", ".txt", ".yml") and p.parent != ROOT or \
                    p.name in ("start.py", "sprint.py", "Cargo.toml", "Cargo.lock", "BASELINE_SHA256.json"):
                out[p.relative_to(ROOT).as_posix()] = sha(p)
    return out


def save(path, data):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    for attempt in range(20):  # antivirus may hold the file for a moment
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.1)


class Run:
    def __init__(self, folder, minutes, state=None):
        self.dir = folder
        self.now = "SETUP"
        self.begin = time.monotonic()
        self.line_at = 0.0
        if state is None:
            for d in ("logs", "failures", "work"):
                (folder / d).mkdir(parents=True)
            state = {"run": folder.name, "minutes": minutes, "used_seconds": 0.0, "sessions": 0, "gates": {},
                     "failures": 0, "source": source_hashes(), "binaries": {}, "workloads": {}, "soak": None,
                     "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        self.s = state
        self.before = state["used_seconds"]
        state["sessions"] += 1
        self.save()
        self.sampler = Sampler(folder / "telemetry.csv", lambda: self.now)
        self.sampler.start()

    def used(self):
        return self.before + time.monotonic() - self.begin

    def left(self):
        return self.s["minutes"] * 60 - self.used()

    def save(self):
        self.s["used_seconds"] = round(self.used(), 1)
        save(self.dir / "state.json", self.s)

    def say(self, text, force=True):
        if not force and time.monotonic() - self.line_at < 5:
            return
        self.line_at = time.monotonic()
        t = int(self.used())
        done = len(self.s["gates"])
        extra = f" | {self.sampler.last}" if self.sampler.last else ""
        text = f"[{t // 60:02d}:{t % 60:02d} | {done:2d}/{len(GATES)} gates] {self.now} {text}{extra}"
        print(text, flush=True)
        with open(self.dir / "logs" / "progress.log", "a", encoding="utf-8") as f:
            f.write(text + "\n")

    def fail(self, detail, job=None):
        """Add one numbered entry to failures/INDEX.jsonl. Returns its number."""
        self.s["failures"] += 1
        ident = f"F{self.s['failures']:04d}"
        entry = {"index": ident, "gate": self.now, "detail": str(detail)[:2000]}
        if job:
            name = f"failures/{ident}.jsonl"
            (self.dir / name).write_text(job if job.endswith("\n") else job + "\n", encoding="utf-8")
            path = (self.dir / name).relative_to(ROOT)
            entry["job_file"] = name
            entry["repeat"] = f"python -m rc13 run --input {path} --output repeat.jsonl --threads 1"
        with open(self.dir / "failures" / "INDEX.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        self.save()
        self.say(f"FAILURE {ident}: {str(detail).splitlines()[0][:160]}")
        return ident

    def command(self, argv, log, timeout):
        """Run a tool, keep its output, raise GateFailure on a non-zero exit."""
        path = self.dir / "logs" / f"{log}.log"
        with open(path, "wb") as f:
            p = subprocess.Popen([str(a) for a in argv], stdout=f, stderr=subprocess.STDOUT)
            end = time.monotonic() + timeout
            try:
                while p.poll() is None:
                    if time.monotonic() > end:
                        raise GateFailure(f"{log} ran longer than {timeout} s")
                    time.sleep(0.05)
                    self.say(f"running {log}", force=False)
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait()
        text = path.read_text(encoding="utf-8", errors="replace")
        if p.returncode:
            raise GateFailure(f"{log} exited {p.returncode}. " + " / ".join(text.strip().splitlines()[-12:]))
        return text

    def work(self, name):
        return self.dir / "work" / name


# ---------------------------------------------------------------- checking

def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def neighbours(n, edges):
    near = [0] * n
    for a, b in edges:
        near[a] |= 1 << b
        near[b] |= 1 << a
    return near


def witness_problem(job, near, w):
    """Test a FOUND set straight from the definition."""
    if type(w) is not int or w < 0 or w >> job["n"] or bin(w).count("1") != job["k"]:
        return "witness has the wrong size"
    for a, b in job["edges"]:
        if w >> a & 1 and w >> b & 1:
            both = near[a] & near[b]
            if not both:
                return f"witness holds the maximal 2-clique {a},{b}"
            if both & w:
                return f"witness holds a triangle on {a},{b}"
    return None


def problem(job, near, largest, answer):
    """Compare one answer with the checker's largest set size (-1 means a K4 exists)."""
    if list(answer) != ["id", "status", "witness", "nodes"] or answer["id"] != job["id"]:
        return "wrong fields, id or order"
    status, w, nodes = answer["status"], answer["witness"], answer["nodes"]
    if type(nodes) is not int or not 0 <= nodes <= job["budget"]:
        return "node count outside the budget"
    if largest < 0:
        want = "NOT_APPLICABLE"
    elif job["budget"] == 0:
        want = "HOLD_BUDGET"
    else:
        want = "FOUND" if job["k"] <= largest else "EXHAUSTED"
    if status != want:
        return f"status {status}, checker says {want}"
    if status == "FOUND":
        return witness_problem(job, near, w)
    return None if w is None else "witness on a job without one"


def oracle(run, items, note=""):
    """Largest set size for each (n, edges), from the separate rc13-oracle program on all cores."""
    if not items:
        return []
    order = sorted(range(len(items)), key=lambda i: -items[i][0])  # spread the big graphs
    parts = [p for p in (order[c::CORES * 3] for c in range(CORES * 3)) if p]
    waiting, active, answer = list(enumerate(parts)), [], [None] * len(items)
    try:
        while waiting or active:
            while waiting and len(active) < CORES:
                c, part = waiting.pop(0)
                src, dst = run.work(f"oracle{c}.in"), run.work(f"oracle{c}.out")
                src.write_text("".join(f"{items[i][0]} {len(items[i][1])} " + " ".join(f"{a} {b}" for a, b in items[i][1]) + "\n"
                                       for i in part), encoding="ascii")
                with open(src, "rb") as fi, open(dst, "wb") as fo:
                    active.append((subprocess.Popen([batch.ORACLE], stdin=fi, stdout=fo, stderr=subprocess.DEVNULL), part, dst))
            for item in active[:]:
                p, part, dst = item
                if p.poll() is not None:
                    active.remove(item)
                    values = dst.read_text().split()
                    if p.returncode or len(values) != len(part):
                        raise GateFailure(f"checker stopped with code {p.returncode}")
                    for i, v in zip(part, values):
                        answer[i] = int(v)
            time.sleep(0.005)
            run.say(f"{note}independent checker: {sum(a is not None for a in answer)}/{len(items)} graphs", force=False)
    finally:
        for p, _, _ in active:
            p.kill()
            p.wait()
    return answer


def audit_answers(run, jobs, answers, largest, copies):
    """Check every answer; record failures; return how many were wrong."""
    if len(jobs) != len(answers):
        run.fail(f"{len(jobs)} jobs but {len(answers)} answers")
        return 1
    wrong = 0
    near = None
    for i, (job, answer) in enumerate(zip(jobs, answers)):
        if i % copies == 0:
            near = neighbours(job["n"], job["edges"])
        why = problem(job, near, largest[i // copies], answer)
        if why:
            wrong += 1
            if wrong <= MAX_RECORDED:
                run.fail(f"job {job['id']}: {why}", json.dumps(job, separators=(",", ":")))
        if i % 2000 == 0:
            run.say(f"checking answers: {i}/{len(jobs)}", force=False)
    return wrong


# ------------------------------------------------------------------- gates

@gate("G01", "Toolchain")
def toolchain(run):
    if sys.version_info < (3, 10):
        raise GateFailure("Python 3.10 or later is needed")
    if not shutil.which("cargo") or not shutil.which("rustc"):
        raise GateFailure("cargo or rustc is not on PATH")
    text = run.command(["rustc", "-vV"], "rustc", 30)
    arm = platform.machine().upper() == "ARM64" or os.environ.get("PROCESSOR_ARCHITEW6432", "").upper() == "ARM64"
    if os.name == "nt" and arm and "host: aarch64-pc-windows-msvc" not in text:
        raise GateFailure("this laptop needs the aarch64-pc-windows-msvc toolchain")
    return {"rustc": text.splitlines()[0], "host": next(x for x in text.splitlines() if x.startswith("host:"))[6:]}


def baseline_changes():
    want = json.loads((ROOT / "BASELINE_SHA256.json").read_text())
    return [f for f, h in want.items() if not (ROOT / f).is_file() or sha(ROOT / f) != h], want


@gate("G02", "Public DEV-01 baseline files unchanged")
def baseline(run):
    changed, want = baseline_changes()
    if changed:
        raise GateFailure("changed or missing: " + ", ".join(changed))
    return {"files": len(want)}


@gate("G03", "Python tests")
def python_tests(run):
    text = run.command([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], "python_tests", 180)
    return {"summary": text.strip().splitlines()[-1]}


@gate("G04", "Rust tests", "G01")
def rust_tests(run):
    text = run.command(["cargo", "test", "--offline", "--locked"], "rust_tests", 300)
    return {"passed": sum(line.endswith("... ok") for line in text.splitlines())}


@gate("G05", "Release build", "G01")
def build(run):
    run.command(["cargo", "build", "--release", "--offline", "--locked"], "release_build", 300)
    folder = ROOT / "target" / "release"
    run.s["binaries"] = {n: sha(folder / (n + batch.EXE)) for n in ("rc13-kernel", "rc13-batch", "rc13-oracle")}
    return {"binaries": run.s["binaries"]}


@gate("G06", "DEV-01 416-case gate", "G05")
def dev01(run):
    text = run.command([sys.executable, "-m", "rc13", "verify"], "dev01_verify", 180)
    result = json.loads(text)
    if result["status"] != "PASS" or result["synthetic_differential_cases"] != 416:
        raise GateFailure("unexpected DEV-01 result")
    return {"cases": 416}


@gate("G07", "Batch command contract", "G05")
def contract(run):
    os.environ["RC13_REQUIRE_NATIVE"] = "1"
    text = run.command([sys.executable, "-m", "unittest", "tests.test_batch", "-v"], "batch_contract", 180)
    if "skipped" in text:
        raise GateFailure("a native test was skipped")
    return {"summary": next(x for x in text.splitlines() if x.startswith("Ran "))}


@gate("G08", "Seeded workloads match their published hashes")
def make_workloads(run):
    want = json.loads((ROOT / "fixtures" / "workload_sha256.json").read_text())
    out = {}
    for name in workloads.WORKLOADS:
        jobs, digest = workloads.write_workload(name, run.work(f"{name}.jsonl"), lambda t: run.say(t, force=False))
        out[name] = {"jobs": jobs, "sha256": digest}
        if want.get(name) != digest:
            raise GateFailure(f"{name} is {digest}, expected {want.get(name)}")
    run.s["workloads"] = out
    return out


@gate("G09", "Answers match Python brute force, n = 0 to 13", "G05")
def brute(run):
    from rc13.reference import brute_force, graph_reference
    r = random.Random(130109)
    lines, expect = [], []
    for i in range(700):
        n = i % 14
        edges = [(a, b) for a in range(n) for b in range(a + 1, n) if r.random() < (0.15, 0.3, 0.5, 0.8)[i // 14 % 4]]
        ref = graph_reference(n, edges)
        for k in range(n + 1):
            lines.append(workloads.job_line(f"B-{i}-{k}", n, edges, k))
            expect.append(None if not ref["k4_free"] else brute_force(n, ref["maximal_23"], k) is not None)
        run.say(f"brute force: {i}/700 graphs", force=False)
    src, dst = run.work("brute.jsonl"), run.work("brute.out.jsonl")
    src.write_text("".join(lines), encoding="utf-8", newline="\n")
    batch.run_file(src, dst, CORES)
    answers, wrong = read_jsonl(dst), 0
    if len(answers) != len(lines):
        raise GateFailure("answer count differs")
    for text, yes, answer in zip(lines, expect, answers):
        job = json.loads(text)
        largest = -1 if yes is None else job["k"] if yes else job["k"] - 1
        why = problem(job, neighbours(job["n"], job["edges"]), largest, answer)
        if job["k"] == 0 and yes is False:
            why = "brute force rejects the empty set"
        if why:
            wrong += 1
            if wrong <= MAX_RECORDED:
                run.fail(f"job {job['id']}: {why}", text)
    if wrong:
        raise GateFailure(f"{wrong} wrong answers")
    return {"jobs": len(lines), "not_applicable": expect.count(None)}


@gate("G10", "Benchmark answers match the separate Rust checker, n = 12 to 30", "G05", "G08")
def full_check(run):
    out, wrong = {}, 0
    for name in workloads.WORKLOADS:
        src, dst = run.work(f"{name}.jsonl"), run.work(f"{name}.answers.jsonl")
        batch.run_file(src, dst, CORES)
        jobs, answers = read_jsonl(src), read_jsonl(dst)
        largest = oracle(run, [(j["n"], j["edges"]) for j in jobs[::workloads.COPIES]])
        bad = audit_answers(run, jobs, answers, largest, workloads.COPIES)
        wrong += bad
        count = {}
        for a in answers:
            count[a["status"]] = count.get(a["status"], 0) + 1
        out[name] = {"jobs": len(jobs), "wrong": bad, "status": count, "max_nodes": max(a["nodes"] for a in answers),
                     "answers_sha256": sha(dst),
                     "statuses_sha256": hashlib.sha256("".join(f"{a['id']} {a['status']}\n" for a in answers).encode()).hexdigest()}
        run.say(f"{name}: {len(jobs)} jobs checked, {bad} wrong")
    if wrong:
        raise GateFailure(f"{wrong} wrong answers")
    return out


@gate("G11", "The checker catches planted wrong answers", "G10")
def checker_test(run):
    name = "W1_SMALL"
    jobs = read_jsonl(run.work(f"{name}.jsonl"))[:4000]
    answers = read_jsonl(run.work(f"{name}.answers.jsonl"))[:4000]
    largest = oracle(run, [(j["n"], j["edges"]) for j in jobs[::workloads.COPIES]])
    caught = total = 0
    for i, (job, good) in enumerate(zip(jobs, answers)):
        near = neighbours(job["n"], job["edges"])
        bad = dict(good)
        if good["status"] == "FOUND" and i % 2:
            bad["witness"] = good["witness"] ^ 1
        elif good["status"] == "FOUND":
            bad.update(status="EXHAUSTED", witness=None)
        else:
            bad.update(status="FOUND", witness=(1 << job["k"]) - 1)
        total += 1
        caught += problem(job, near, largest[i // workloads.COPIES], bad) is not None
    if caught != total:
        raise GateFailure(f"caught only {caught} of {total}")
    return {"planted": total, "caught": caught}


def bench_input(run):
    """All three workloads, repeated four times, as one file."""
    path = run.work("BENCH.jsonl")
    if not path.exists():
        with open(path, "wb") as f:
            for _ in range(4):
                for name in workloads.WORKLOADS:
                    with open(run.work(f"{name}.jsonl"), "rb") as g:
                        shutil.copyfileobj(g, f, 1 << 20)
    return path


def measure(run, source, threads, repeats, tag):
    """Full command time, Python start-up included, plus the engine's own numbers."""
    walls, stats, digest = [], [], set()
    out, stat = run.work(f"{tag}.out.jsonl"), run.work(f"{tag}.stats.json")
    for i in range(repeats):
        t = time.perf_counter()
        p = subprocess.run([sys.executable, "-m", "rc13", "run", "--input", str(source), "--output", str(out),
                            "--threads", str(threads), "--stats", str(stat)], capture_output=True, text=True, timeout=300)
        walls.append(time.perf_counter() - t)
        if p.returncode:
            raise GateFailure(f"{tag} exited {p.returncode}: {p.stderr.strip()[:500]}")
        stats.append(json.loads(stat.read_text()))
        digest.add(sha(out))
        run.say(f"{tag}: run {i + 1}/{repeats}, {stats[-1]['engine_seconds']:.3f} s in the engine")
    if len(digest) != 1:
        raise GateFailure("repeated runs gave different answers")
    out.unlink()

    def mid(key):
        v = [s[key] for s in stats if s[key] is not None]
        return statistics.median(v) if v else None
    engine, cpu, peak = mid("engine_seconds"), mid("cpu_seconds"), mid("peak_bytes")
    return {"threads": threads, "repeats": repeats, "jobs": stats[0]["jobs"], "nodes": stats[0]["nodes"],
            "command_seconds": round(statistics.median(walls), 4), "engine_seconds": round(engine, 4),
            "engine_seconds_all": [round(s["engine_seconds"], 4) for s in stats],
            "jobs_per_second": round(stats[0]["jobs"] / engine), "engine_cpu_seconds": cpu and round(cpu, 3),
            "cores_busy": cpu and round(cpu / engine, 2), "engine_peak_mib": peak and round(peak / 2**20, 1),
            "answers_sha256": digest.pop()}


@gate("G12", "Serial measurement", "G05", "G08")
def serial(run):
    source = bench_input(run)
    return {"input_sha256": sha(source), "power": power_state(), **measure(run, source, 1, 5, "serial")}


@gate("G13", "All-core measurement, same input and same answers", "G12")
def all_cores(run):
    base = run.s["gates"]["G12"]["result"]
    source = bench_input(run)
    if sha(source) != base["input_sha256"]:
        raise GateFailure("input changed since the serial run")
    out = {"power": power_state()}
    for threads in sorted({min(4, CORES), CORES}):
        m = measure(run, source, threads, 5, f"threads{threads}")
        if m["answers_sha256"] != base["answers_sha256"]:
            raise GateFailure(f"{threads} threads gave different answers from serial")
        m["speedup_engine"] = round(base["engine_seconds"] / m["engine_seconds"], 2)
        m["speedup_command"] = round(base["command_seconds"] / m["command_seconds"], 2)
        out[f"threads_{threads}"] = m
    out["all_cores"] = CORES
    return out


@gate("G14", "DEV-01 comparison on the same jobs, n = 12 to 17", "G06", "G08")
def compare_dev01(run):
    from rc13.native import run_native
    picked = read_jsonl(run.work("W1_SMALL.jsonl"))[:1200]
    src, dst = run.work("dev01.jsonl"), run.work("dev01.out.jsonl")
    src.write_text("".join(json.dumps(j, separators=(",", ":")) + "\n" for j in picked), encoding="utf-8", newline="\n")
    t = time.perf_counter()
    old = []
    for i, j in enumerate(picked):
        old.append(run_native(j["n"], j["edges"], j["k"], j["budget"]))
        run.say(f"DEV-01, one process per graph: {i}/{len(picked)}", force=False)
    old_seconds = time.perf_counter() - t
    new_stats = batch.run_file(src, dst, 1)
    new = read_jsonl(dst)
    differ = [i for i, (a, b) in enumerate(zip(old, new)) if a["status"] != b["status"]]
    for i in differ[:MAX_RECORDED]:
        run.fail(f"DEV-01 says {old[i]['status']}, batch says {new[i]['status']}", json.dumps(picked[i], separators=(",", ":")))
    if differ or len(old) != len(new):
        raise GateFailure(f"{len(differ)} statuses differ")
    return {"jobs": len(picked), "dev01_seconds": round(old_seconds, 3), "batch_seconds": round(new_stats["process_seconds"], 4),
            "times_faster": round(old_seconds / new_stats["process_seconds"]), "dev01_nodes": sum(x["nodes"] for x in old),
            "batch_nodes": sum(x["nodes"] for x in new)}


@gate("G15", "Soak: new seeded graphs until the time target", "G10")
def soak(run):
    s = run.s["soak"] or {"next_chunk": 0, "graphs": 0, "jobs": 0, "wrong": 0}
    longest = 0.0
    while s["next_chunk"] == 0 or run.left() > RESERVE + longest * 1.3:
        t = time.monotonic()
        seed = workloads.SOAK_SEED + s["next_chunk"]
        lines, items = [], []
        for i, (n, edges) in enumerate(workloads.graphs(seed, 200 * CORES, 12, 30, (0.2, 0.35, 0.6, 1.0))):
            items.append((n, edges))
            lines += [workloads.job_line(f"S{seed}-{i}-{j}", n, edges, k) for j, k in enumerate(workloads.k_values(n))]
        src, dst = run.work("soak.jsonl"), run.work("soak.out.jsonl")
        src.write_text("".join(lines), encoding="utf-8", newline="\n")
        batch.run_file(src, dst, CORES)
        s["wrong"] += audit_answers(run, [json.loads(x) for x in lines], read_jsonl(dst),
                                    oracle(run, items, f"{s['jobs']} jobs done, {s['wrong']} wrong, {max(0, run.left()):.0f} s left; "),
                                    workloads.COPIES)
        s["next_chunk"] += 1
        s["graphs"] += len(items)
        s["jobs"] += len(lines)
        run.s["soak"] = s
        run.save()  # checkpoint: a resumed run starts at the next seed
        longest = max(longest, time.monotonic() - t)
        run.say(f"soak chunk {s['next_chunk']}: {s['jobs']} jobs, {s['wrong']} wrong, {max(0, run.left()):.0f} s left", force=False)
        if s["wrong"] > 200:
            break
    if s["wrong"]:
        raise GateFailure(f"{s['wrong']} wrong answers")
    return {**s, "first_seed": workloads.SOAK_SEED}


@gate("G16", "Source and programs unchanged during the run", "G05")
def unchanged(run):
    now = source_hashes()
    changed = sorted(f for f in set(now) | set(run.s["source"]) if now.get(f) != run.s["source"].get(f))
    folder = ROOT / "target" / "release"
    changed += [n for n, h in run.s["binaries"].items() if sha(folder / (n + batch.EXE)) != h]
    changed += baseline_changes()[0]
    if changed:
        raise GateFailure("changed: " + ", ".join(changed))
    return {"source_files": len(now)}


# ------------------------------------------------------------------ report

def report(run, status, telemetry):
    g = run.s["gates"]
    lines = ["# RC13 Claude sprint: " + status, "",
             f"- Run: {run.s['run']}, {run.s['used_seconds']:.0f} s used, {run.s['sessions']} session(s)",
             f"- Machine: {platform.platform()}, {platform.machine()}, {CORES} logical cores, Python {platform.python_version()}",
             "- Scope: synthetic graphs only. Public source checks only. No production promotion.", "",
             "| Gate | Result | Seconds | Title |", "|---|---|---|---|"]
    for ident, title, _, _ in GATES:
        x = g.get(ident, {"status": "NOT RUN", "seconds": 0})
        lines.append(f"| {ident} | {x['status']} | {x['seconds']} | {title} |")
    rows = []
    if g.get("G12", {}).get("status") == "PASS":
        rows.append(g["G12"]["result"])
    if g.get("G13", {}).get("status") == "PASS":
        rows += [v for k, v in g["G13"]["result"].items() if k.startswith("threads_")]
    if rows:
        lines += ["", f"## Speed (medians of 5 runs, identical input, power: {g['G12']['result']['power']})", "",
                  "| Threads | Engine s | Whole command s | Jobs/s | Speed-up | Cores busy | Engine peak MiB |", "|---|---|---|---|---|---|---|"]
        lines += [f"| {m['threads']} | {m['engine_seconds']} | {m['command_seconds']} | {m['jobs_per_second']} | "
                  f"{m.get('speedup_engine', 1)}x | {m['cores_busy']} | {m['engine_peak_mib']} |" for m in rows]
    if g.get("G14", {}).get("status") == "PASS":
        c = g["G14"]["result"]
        lines += ["", f"DEV-01 took {c['dev01_seconds']} s and {c['dev01_nodes']} nodes for {c['jobs']} jobs. "
                  f"Batch, one thread: {c['batch_seconds']} s and {c['batch_nodes']} nodes."]
    if run.s["soak"]:
        lines += ["", f"Soak: {run.s['soak']['jobs']} jobs, {run.s['soak']['wrong']} wrong."]
    lines += ["", f"Telemetry: {json.dumps(telemetry)}", f"Failures recorded: {run.s['failures']} (failures/INDEX.jsonl)"]
    if any(x["status"] == "FAIL" for x in g.values()):
        lines += ["", "## Failed gates", ""] + [f"- {i}: {x['detail'][:600]}" for i, x in sorted(g.items()) if x["status"] == "FAIL"]
    return "\n".join(lines) + "\n"


def finish(run):
    run.now = "AUDIT"
    telemetry = run.sampler.finish()
    results = [run.s["gates"].get(i, {}).get("status") for i, *_ in GATES]
    status = "PASS" if all(x == "PASS" for x in results) and not run.s["failures"] else "FAIL"
    run.s["status"] = status
    run.s["telemetry"] = telemetry
    run.save()
    text = report(run, status, telemetry)
    (run.dir / "REPORT.md").write_text(text, encoding="utf-8")
    audit = ROOT / "audit"
    audit.mkdir(exist_ok=True)
    path = audit / f"RC13_CLAUDE_AUDIT_{run.s['run']}_{status}.zip"
    entries = [p for p in sorted(run.dir.rglob("*")) if p.is_file() and "work" not in p.relative_to(run.dir).parts]
    entries += [ROOT / f for f in run.s["source"] if (ROOT / f).is_file()]
    sums = []
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in entries:
            name = p.relative_to(run.dir).as_posix() if run.dir in p.parents else "source/" + p.relative_to(ROOT).as_posix()
            data = p.read_bytes()
            z.writestr(name, data)
            sums.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
        z.writestr("SHA256SUMS", "\n".join(sums) + "\n")
    with zipfile.ZipFile(path) as z:
        if z.testzip():
            raise RuntimeError("the audit ZIP is damaged")
    shutil.rmtree(run.dir / "work", ignore_errors=True)
    print("\n" + text)
    print(f"RC13 CLAUDE SPRINT {status}\nAudit ZIP: {path}\nSHA-256: {sha(path)}")
    return 0 if status == "PASS" else 1


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--minutes", type=float, default=10.0)
    a.add_argument("--resume", action="store_true")
    o = a.parse_args()
    if not 1 <= o.minutes <= 120:
        a.error("--minutes must be 1 to 120")
    runs = ROOT / "runs"
    runs.mkdir(exist_ok=True)
    if o.resume:
        found = [(p, json.loads((p / "state.json").read_text(encoding="utf-8"))) for p in sorted(runs.iterdir()) if (p / "state.json").is_file()]
        found = [x for x in found if "status" not in x[1]]
        if not found:
            sys.exit("No unfinished run. Start a new one with: python sprint.py")
        folder, state = found[-1]
        if state["source"] != source_hashes():
            sys.exit("The source changed since that run started. Start a new one with: python sprint.py")
        folder_bin = ROOT / "target" / "release"
        for name, h in state["binaries"].items():
            p = folder_bin / (name + batch.EXE)
            if not p.is_file() or sha(p) != h:
                sys.exit("The built programs changed since that run started. Start a new one with: python sprint.py")
        run = Run(folder, None, state)
        run.say("resumed")
    else:
        run = Run(runs / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"), o.minutes)
        run.say(f"started, target {o.minutes:g} minutes, {CORES} logical cores, power: {power_state()}")
    try:
        for ident, title, needs, function in GATES:
            if ident in run.s["gates"]:
                continue
            run.now = ident
            bad = [n for n in needs if run.s["gates"][n]["status"] != "PASS"]
            t = time.monotonic()
            if bad:
                entry = {"status": "BLOCKED", "detail": "needs " + ", ".join(bad)}
            else:
                run.say(title)
                try:
                    entry = {"status": "PASS", "result": function(run)}
                except Exception as e:
                    detail = str(e) if isinstance(e, GateFailure) else traceback.format_exc()
                    entry = {"status": "FAIL", "detail": detail}
                    run.fail(detail)
            entry["seconds"] = round(time.monotonic() - t, 1)
            run.s["gates"][ident] = entry
            run.save()
            run.say(entry["status"] + (f" ({entry['detail']})" if bad else f" in {entry['seconds']} s"))
        return finish(run)
    except KeyboardInterrupt:
        run.save()
        run.sampler.finish()
        print("\nStopped. Finished gates are saved. Continue with: python sprint.py --resume", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
