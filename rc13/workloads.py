"""Seeded synthetic workloads. Same bytes on every platform; see WORKLOADS.md.

Only random.Random(seed).random() is used, because that sequence is fixed
across Python versions and operating systems.
"""
import hashlib
import json
import random

BUDGET = 1_000_000
# name: (seed, graphs, lowest n, highest n, share of possible edges tried)
WORKLOADS = {
    "W1_SMALL": (130101, 6000, 12, 17, (0.20, 0.35, 0.60, 1.00)),
    "W2_MEDIUM": (130102, 6000, 18, 23, (0.20, 0.35, 0.60, 1.00)),
    "W3_LARGE": (130103, 6000, 24, 30, (0.20, 0.35, 0.60, 1.00)),
}
COPIES = 4  # each graph is asked at 4 values of k
SOAK_SEED = 990000


def random_graph(r, n, density):
    """Visit vertex pairs in random order; keep a pair with the given chance unless it makes a K4."""
    pairs = [(r.random(), a, b) for a in range(n) for b in range(a + 1, n)]
    pairs.sort()
    near = [0] * n
    edges = []
    for _, a, b in pairs:
        if r.random() >= density:
            continue
        both = near[a] & near[b]
        m = both
        while m:
            c = (m & -m).bit_length() - 1
            if near[c] & both:
                break
            m &= m - 1
        else:
            near[a] |= 1 << b
            near[b] |= 1 << a
            edges.append((a, b))
    edges.sort()
    return edges


def graphs(seed, count, low, high, densities):
    r = random.Random(seed)
    for i in range(count):
        n = low + int(r.random() * (high - low + 1))
        yield n, random_graph(r, n, densities[i % len(densities)])


def k_values(n):
    """Four sizes around the usual limit, so both FOUND and EXHAUSTED occur."""
    return [min(n, n * q // 20) for q in (9, 11, 12, 13)]


def job_line(job_id, n, edges, k, budget=BUDGET):
    return json.dumps({"id": job_id, "n": n, "edges": edges, "k": k, "budget": budget}, separators=(",", ":")) + "\n"


def write_workload(name, path, progress=None):
    """Write the job file. Returns (jobs, sha256)."""
    seed, count, low, high, densities = WORKLOADS[name]
    digest = hashlib.sha256()
    jobs = 0
    with open(path, "wb") as f:
        for i, (n, edges) in enumerate(graphs(seed, count, low, high, densities)):
            text = "".join(job_line(f"{name}-{i}-{j}", n, edges, k) for j, k in enumerate(k_values(n))).encode()
            f.write(text)
            digest.update(text)
            jobs += COPIES
            if progress and i % 500 == 0:
                progress(f"{name}: {i}/{count} graphs")
    return jobs, digest.hexdigest()


if __name__ == "__main__":
    # python -m rc13.workloads FOLDER writes the job files for use with another build.
    import os
    import sys
    if len(sys.argv) != 2:
        sys.exit("usage: python -m rc13.workloads FOLDER")
    os.makedirs(sys.argv[1], exist_ok=True)
    for each in WORKLOADS:
        print(each, *write_workload(each, os.path.join(sys.argv[1], each + ".jsonl")))
