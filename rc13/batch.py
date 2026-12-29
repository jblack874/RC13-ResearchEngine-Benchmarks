"""`python -m rc13 run`: hand one job file to one native process. No Python fallback."""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = ".exe" if os.name == "nt" else ""
ENGINE = os.path.join(ROOT, "target", "release", "rc13-batch" + EXE)
ORACLE = os.path.join(ROOT, "target", "release", "rc13-oracle" + EXE)
USAGE = "usage: python -m rc13 run --input jobs.jsonl --output results.jsonl --threads N [--stats stats.json]"


def process_usage(p):
    """Wait for p. Return (exit code, peak memory bytes, CPU seconds); None where unavailable."""
    if os.name == "nt":
        code = p.wait()
        import ctypes
        from ctypes import wintypes

        class Memory(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (f, ctypes.c_size_t) for f in ("peak", "now", "a", "b", "c", "d", "e", "f")]
        try:
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = wintypes.HANDLE(int(p._handle))
            m = Memory()
            m.cb = ctypes.sizeof(m)
            k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Memory), wintypes.DWORD]
            k.K32GetProcessMemoryInfo.restype = wintypes.BOOL
            peak = m.peak if k.K32GetProcessMemoryInfo(handle, ctypes.byref(m), m.cb) else None
            t = [wintypes.FILETIME() for _ in range(4)]
            k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
            k.GetProcessTimes.restype = wintypes.BOOL
            ok = k.GetProcessTimes(handle, *[ctypes.byref(x) for x in t])
            cpu = sum((x.dwHighDateTime << 32) + x.dwLowDateTime for x in t[2:]) / 1e7 if ok else None
            return code, peak, cpu
        except (AttributeError, OSError, ValueError):
            return code, None, None
    _, status, r = os.wait4(p.pid, 0)
    p.returncode = os.waitstatus_to_exitcode(status)
    return p.returncode, r.ru_maxrss * (1 if sys.platform == "darwin" else 1024), r.ru_utime + r.ru_stime


def run_file(source, target, threads):
    """Run one batch. Returns a stats dict; raises RuntimeError with the engine's message."""
    if not os.path.isfile(ENGINE):
        raise RuntimeError("Rust batch engine missing. Run: python start.py")
    if os.path.exists(target) and os.path.samefile(source, target):
        raise RuntimeError("input and output must be different files")
    begin = time.perf_counter()
    p = subprocess.Popen([ENGINE, os.fspath(source), os.fspath(target), str(threads)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = p.stdout.read(), p.stderr.read()  # both are at most one short line
    p.stdout.close()
    p.stderr.close()
    code, peak, cpu = process_usage(p)
    wall = time.perf_counter() - begin
    if code:
        raise RuntimeError(err.decode("utf-8", "replace").strip() or f"engine exited {code}")
    import json
    stats = json.loads(out)
    own = stats.pop("self_peak_bytes")
    stats.update(process_seconds=round(wall, 6), peak_bytes=own or peak, cpu_seconds=cpu)
    return stats


def main(argv):
    opts = {"--input": None, "--output": None, "--threads": None, "--stats": None}
    if argv in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    it = iter(argv)
    for a in it:
        name, eq, value = a.partition("=")
        if name not in opts or opts[name] is not None:
            print(USAGE, file=sys.stderr)
            return 2
        opts[name] = value if eq else next(it, None)
    threads = opts["--threads"] or "1"
    if not opts["--input"] or not opts["--output"] or not threads.isdigit() or not 1 <= int(threads) <= 256:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        stats = run_file(opts["--input"], opts["--output"], int(threads))
    except (RuntimeError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    if opts["--stats"]:
        import json
        with open(opts["--stats"], "w", encoding="utf-8") as f:
            json.dump(stats, f)
    return 0
