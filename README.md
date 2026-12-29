# RC13 ResearchEngine Benchmarks

![Rust](https://img.shields.io/badge/Rust-2021-97522e) ![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab) ![Benchmark host](https://img.shields.io/badge/Windows-ARM64-0078d4)

**How quickly can two graph search engines reach the same verifiable answer?** RC13 compares a parallel Rust solver and a serial reference implementation on deterministic graphs. Python orchestrates builds, checks witnesses and collects process-tree measurements.

[Quick start](#quick-start) · [Mathematics](#mathematics) · [Workloads](WORKLOADS.md) · [Results](#results) · [Reproducibility](#reproducibility)

## Quick start

Use a full Git clone, Python 3.10+ and stable Rust with a system linker. The shared measurement runner targets 64-bit Python and native Rust on Windows ARM64 with MSVC and the Windows SDK. Check that `rustc -vV` reports `aarch64-pc-windows-msvc`. Both D1 engines use only their standard libraries.

```powershell
git clone https://github.com/jblack874/RC13-ResearchEngine-Benchmarks.git
Set-Location RC13-ResearchEngine-Benchmarks
python start.py
python -m unittest discover -s tests -v
python -m rc13 run --input serial/fixtures/jobs.jsonl --output parallel.jsonl --threads 4
Get-Content parallel.jsonl
```

Run the serial implementation from its own directory so Python resolves its local package.

```powershell
Push-Location serial
python start.py
python -m rc13 run --input fixtures/jobs.jsonl --output serial.jsonl --threads 1
python profile_batch.py
Pop-Location
```

## Mathematics

For a simple undirected graph with no four-vertex clique, can we select exactly **k** vertices without containing any maximal clique of size two or three?

- A forbidden pair is an edge whose endpoints have no common neighbor.
- Every triangle is forbidden. Within this domain no triangle extends to a larger clique.
- Isolated vertices are allowed. Two adjacent vertices may both be chosen when their edge belongs to a triangle, provided the full triangle is absent.

For a triangle on vertices 0, 1 and 2 plus a disjoint edge on 3 and 4, at most two triangle vertices and one edge endpoint can be chosen. The optimum is three. The mask 11 selects vertices 0, 1 and 3.

```json
{"id":"example","n":5,"edges":[[0,1],[0,2],[1,2],[3,4]],"k":3,"budget":1000000}
```

One job per line. Use string or integer IDs, unique edges with `0 <= u < v < n`, `0 <= k <= n <= 30` and a budget of 0–1,000,000 nodes. DEV-01 functions retain their original 20-vertex limit. Each ordered output record contains `id`, `status`, `witness` and `nodes`.

| Status | Interpretation |
|---|---|
| FOUND | A size-k bitmask passes the predicate. Bit i denotes vertex i. |
| EXHAUSTED | The solver completed the search without a feasible set. The benchmark checks the result against an oracle. |
| HOLD_BUDGET | Search stopped at its node cap. This instance remains unsolved. |
| NOT_APPLICABLE | The graph contains a four-vertex clique. |

## Architecture

```mermaid
flowchart TD
    W[Seeded graph families] --> J[Ordered JSONL jobs]
    J --> A[Serial Python adapter]
    A --> B[Rust deletion search]
    J --> C[Parallel Rust batch solver]
    W --> O[Separate maximum cardinality oracle]
    B --> V[Status and witness checks]
    C --> V
    O --> V
    V --> R[Local audit and timing summary]
```

| Component | Role |
|---|---|
| [Root engine](src/batch.rs) | Claude D1. Native parsing, bitsets, constraint propagation and branch search. |
| [Serial engine](serial/) | ChatGPT D1. One process per batch, memoized deletion search, atomic output. |
| [Oracle](src/bin/rc13-oracle.rs) | Enumerates include/exclude choices and bounds the largest feasible cardinality using the remaining vertices. |
| [Harness](bench/) | Exports pinned revisions, alternates timed runs and validates local results. |
| [Sprint](sprint.py) | Separate native acceptance, calibration, generated jobs, telemetry and soak testing. |

## Results

**Preliminary serial measurements** from two completed trials per engine on a Snapdragon X Windows ARM64 host. Each trial processed the same 288,000 public jobs, including Python startup and file I/O.

| Engine | Trial 1 | Trial 2 | Mean | Observed peak process-tree commit |
|---|---:|---:|---:|---:|
| ChatGPT D1 | 162.0974 s | 156.5632 s | 159.3303 s | 27.82–28.08 MiB |
| Claude D1 | 4.7834 s | 5.0114 s | 4.8974 s | 28.91–29.26 MiB |

Each completed trial reported 228,504 feasible and 59,496 exhausted jobs, zero holds and zero detected errors. The run was interrupted before five repeats. These means describe the completed sample only. A four-worker head-to-head comparison remains unavailable because the serial engine supports one worker.

## Reproducibility

[DEV-01](https://github.com/jblack874/RC13-ResearchEngine-Benchmarks/commit/91dde72a7646c9cfbb332f7f96e1e5238c9aad5b) is the common ancestor. The [pins](bench/pins.py) select [ChatGPT D1](https://github.com/jblack874/RC13-ResearchEngine-Benchmarks/pull/1) and [Claude D1](https://github.com/jblack874/RC13-ResearchEngine-Benchmarks/pull/2) independently of subsequent changes to main. The [shared harness](https://github.com/jblack874/RC13-ResearchEngine-Benchmarks/pull/3) uses three public families covering 18,000 graphs and 72,000 job IDs. The full input repeats the sequence four times.

```powershell
python -m unittest discover -s bench -v
python bench/compare.py
```

The default sample uses 1,200 jobs. Use `python bench/compare.py --full` for 288,000 jobs per timed trial. Both modes also run separate native suites. Timed groups include five serial trials per engine and five four-worker trials for Claude. The Windows job object measures peak committed memory, CPU and wall time. Working-set figures from separate profilers are not interchangeable.

<details>
<summary>Resume an interrupted full comparison</summary>

Keep the original run folder, binaries, workload files, oracle output and interrupted ZIP intact. Use the original Python and Rust installations. Supply independently recorded SHA-256 digests for the original archive and its compare.py.

```powershell
python bench/resume.py RUN_DIRECTORY ARCHIVE_SHA256 RUNNER_SHA256
```

The runner verifies saved records, checkpoints each new successful trial and writes its audit under D1_resume. Repeat the same command after an interruption. A partly executed trial has to start again. The separate sprint has its own acceptance and performance workloads. Keep all result archives private.

</details>

### Interpretation and limits

Correctness and solved counts come first. Compare median wall time on equivalent workloads, then peak memory for close results. Different valid witnesses and search node counts are expected between algorithms. The oracle and parallel engine originate from the same contributor. The verifier also checks published status hashes and witnesses directly. Finite benchmarks do not establish general mathematical proofs.

Future work includes stronger negative-result certificates, larger independently checked graph families and equivalent parallel configurations.
