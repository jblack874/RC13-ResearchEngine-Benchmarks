# Workloads for comparison

All synthetic. The same seed gives the same bytes on Windows, Linux and any Python 3.10+.

| Name | Seed | n | Graphs | Jobs | FOUND / EXHAUSTED | Job file SHA-256 | Status SHA-256 |
|---|---|---|---|---|---|---|---|
| W1_SMALL | 130101 | 12-17 | 6000 | 24000 | 22406 / 1594 | `1c7850f2c6b8cc9db8bc9553dac50523d439aba28ce97c5343d6f54aafeadb2a` | `17fcf8e24e23ec948edabd9894ed39612387ebdb864624fec3c79f7d22b0cfe2` |
| W2_MEDIUM | 130102 | 18-23 | 6000 | 24000 | 19571 / 4429 | `4ceb67ec4c5f350a2fcfd4efb1da5df5624151e95f42e70bd2699155c5b188b1` | `c19aefef153ca111a23b8c968719c6180a76e5d4d1a96cae4da190068bd709a7` |
| W3_LARGE | 130103 | 24-30 | 6000 | 24000 | 15149 / 8851 | `7bf1ef42801aa8cac67186ef606997b8362ae948b54387ef3ff4a02df6471b51` | `aeb53750c9f00b1f49850502e336b8bd330dd3f982a8754e24d86f98ad50f4f2` |

- **Graphs:** K4-free. Vertex pairs are visited in seeded random order. Each is kept with chance 0.20, 0.35, 0.60 or 1.00 (rotating by graph) unless it would make a K4.
- **Jobs:** each graph is asked at k = 9n/20, 11n/20, 12n/20 and 13n/20, rounded down. Budget is 1,000,000 nodes.
- **Status SHA-256:** hash of one `id status` line per job, in order, each ending in a newline. Any correct engine must match it. Witnesses and node counts may differ between engines.
- **BENCH:** W1, W2, W3 in that order, repeated four times: 288,000 jobs. Used for the serial and all-core timings, 5 runs each, median reported.
- **Soak:** seeds from 990000 upward, one per chunk, 200 graphs per logical core, n = 12-30, same rules.

Write the job files for another build:

    python -m rc13.workloads workload_files

These are public, so they are not the hidden scoring jobs.
