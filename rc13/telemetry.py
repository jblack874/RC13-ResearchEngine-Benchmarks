"""Whole-machine CPU and memory samples, standard library only."""
import csv
import os
import threading
import time


def _windows():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)

    class Mem(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("load", wintypes.DWORD)] + [
            (f, ctypes.c_ulonglong) for f in ("total", "free", "a", "b", "c", "d", "e")]

    class Power(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                    ("saver", ctypes.c_ubyte), ("life", wintypes.DWORD), ("full", wintypes.DWORD)]
    k.GetSystemTimes.argtypes = [ctypes.POINTER(wintypes.FILETIME)] * 3
    k.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(Mem)]
    k.GetSystemPowerStatus.argtypes = [ctypes.POINTER(Power)]

    def cpu():
        t = [wintypes.FILETIME() for _ in range(3)]
        if not k.GetSystemTimes(*[ctypes.byref(x) for x in t]):
            raise OSError("GetSystemTimes")
        idle, kernel, user = ((x.dwHighDateTime << 32) + x.dwLowDateTime for x in t)
        return kernel + user - idle, kernel + user  # kernel time includes idle

    def memory():
        m = Mem()
        m.size = ctypes.sizeof(m)
        if not k.GlobalMemoryStatusEx(ctypes.byref(m)):
            raise OSError("GlobalMemoryStatusEx")
        return m.total, m.free

    def power():
        p = Power()
        if not k.GetSystemPowerStatus(ctypes.byref(p)):
            return "unknown"
        return {0: "battery", 1: "plugged in"}.get(p.ac, "unknown") + (", battery saver on" if p.saver == 1 else "")
    return cpu, memory, power


def _linux():
    def cpu():
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:9]]
        return sum(v) - v[3] - v[4], sum(v)

    def memory():
        with open("/proc/meminfo") as f:
            d = {a.split(":")[0]: int(a.split()[1]) * 1024 for a in f}
        return d["MemTotal"], d["MemAvailable"]
    return cpu, memory, lambda: "unknown"


class Sampler(threading.Thread):
    """Appends one row per second. A telemetry error is recorded, not raised."""

    def __init__(self, path, stage):
        super().__init__(daemon=True)
        self.path, self.stage, self.stop, self.error = path, stage, threading.Event(), None
        self.rows, self.cpu_max, self.cpu_sum, self.ram_max, self.ram_total = 0, 0.0, 0.0, 0, 0
        self.last = ""

    def run(self):
        try:
            cpu, memory, _ = _windows() if os.name == "nt" else _linux()
            new = not os.path.exists(self.path)
            with open(self.path, "a", newline="", encoding="utf-8") as f:
                out = csv.writer(f)
                if new:
                    out.writerow(["unix_time", "gate", "cpu_percent", "ram_used_mib", "ram_free_mib"])
                old = cpu()
                while not self.stop.wait(1.0):
                    now = cpu()
                    share = 100 * (now[0] - old[0]) / max(1, now[1] - old[1])
                    old = now
                    total, free = memory()
                    used = total - free
                    self.rows += 1
                    self.cpu_sum += share
                    self.cpu_max = max(self.cpu_max, share)
                    self.ram_max = max(self.ram_max, used)
                    self.ram_total = total
                    self.last = f"CPU {share:3.0f}% | RAM {used / 2**30:.1f}/{total / 2**30:.1f} GiB"
                    out.writerow([round(time.time(), 1), self.stage(), round(share, 1), used >> 20, free >> 20])
                    f.flush()
        except Exception as e:  # keep the run alive; the audit reports it
            self.error = f"{type(e).__name__}: {e}"

    def finish(self):
        self.stop.set()
        self.join(5)
        return {"samples": self.rows, "error": self.error, "cpu_mean_percent": round(self.cpu_sum / max(1, self.rows), 1),
                "cpu_max_percent": round(self.cpu_max, 1), "ram_used_max_mib": self.ram_max >> 20,
                "ram_total_mib": self.ram_total >> 20}


def power_state():
    try:
        return (_windows() if os.name == "nt" else _linux())[2]()
    except Exception:
        return "unknown"
