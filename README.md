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

**Delivery 1 acceptance: PASS — completed December 29, 2026.** The resumed comparison retained four validated trials and completed the remaining eleven. The measured host was a 10-core Snapdragon X X1P64100 running Windows 11 ARM64. The recorded Rust toolchain targeted `aarch64-pc-windows-msvc` (Rust 1.101.0); the Python 3.14.7 orchestration interpreter identified itself as AMD64.

### Identical-workload comparison

Each timed trial processed 288,000 public jobs (18,000 graphs, 72,000 distinct decision jobs repeated four times). Figures are medians of five trials per configuration, including Python startup, native execution and file I/O. Lower wall time is better.

| Metric | ChatGPT D1 (1 worker) | Claude D1 (1 worker) | Claude D1 (4 workers) |
|---|---:|---:|---:|
| Completed trials | 5/5 | 5/5 | 5/5 |
| Solved per trial | 288,000 | 288,000 | 288,000 |
| FOUND / EXHAUSTED | 228,504 / 59,496 | 228,504 / 59,496 | 228,504 / 59,496 |
| Wrong / HOLD_BUDGET | 0 / 0 | 0 / 0 | 0 / 0 |
| Median wall time | 162.0974 s | 4.7834 s | **1.4782 s** |
| Wall time range | 138.2375–203.8154 s | 2.4889–5.0114 s | 1.3573–1.5647 s |
| Median CPU time | 133.9688 s | **3.8906 s** | 4.0156 s |
| Throughput (jobs/s) | 1,777 | 60,208 | **194,837** |
| Reported search nodes | 1,440,583,644 | 2,882,728 | 2,882,728 |
| Median peak process-tree commit | **28.08 MiB** | 29.26 MiB | 29.20 MiB |
| Maximum measured peak commit | 28.18 MiB | 29.31 MiB | 29.28 MiB |

**Winner on the published D1 workload: Claude.** At one worker, Claude was 33.89× faster (ChatGPT wall time divided by Claude wall time). Claude's four-worker configuration achieved a further 3.24× speedup, or 109.66× relative to the ChatGPT serial configuration. The latter is not an equal-worker comparison: ChatGPT D1 only supports one worker.

The principal algorithmic difference is the parallel engine's forced moves, constraint elimination, degree-based and disjoint-set lower bounds, and selective delete/keep branching, rather than parallelism alone. Reported node counts differ by approximately 499.7×; the algorithms count search nodes differently, so that ratio is descriptive, not a calibrated measure of operations.

### Verification and limits

- All 15 timed trial records reconciled; four original completed records preserved and eleven remaining trials completed.
- Independent post-run review checked all 864,000 retained output rows (one 288,000-row result per configuration), including order, every FOUND witness, node budgets, counts and published oracle status hashes. All five recorded output hashes in each group match the retained output; Claude's one- and four-worker files are byte-identical.
- DEV-01 regression acceptance records indicate PASS for both engines. The supplemental Claude sprint records 16/16 passing gates and 912,000 soak jobs with zero wrong answers. The post-run review verified the supplemental manifest and recorded results; it did not independently rerun the native binaries or soak test.
- Post-run review verified the outer audit manifest (7/7), resumed payload manifest (18/18), supplemental sprint manifest (49/49), source package hashes, workload hashes, pinned identities and recalculated medians.
- Peak **committed memory** for the process tree is not physical peak RSS/working set. This is a public synthetic benchmark, not the original hidden scoring corpus or a general mathematical proof. The private audit and historical recovery material are intentionally excluded from this repository.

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
