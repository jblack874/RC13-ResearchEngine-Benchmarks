# RC13 | Claude Delivery 1

Batch solver and separate checker for synthetic graphs. Run `python sprint.py` for the native sprint. G02 covers only the public baseline subset. Keep local output out of version control.

Use Python 3.10+ and a native Rust toolchain with a system linker. Run `python start.py` from this directory to build offline and execute the acceptance tests. Use `python -m rc13 demo` after a successful build.

## Shared benchmark

Use a full Git clone with both engine branches fetched. The harness exports the commits in bench/pins.py into a fresh sibling directory. No external source archives are needed. Native execution targets Windows ARM64, 64-bit Python 3.10+, Git, Rust and the MSVC linker.

- Run `python -m unittest discover -s bench -v` for validator tests.
- Run `python bench/compare.py` for a balanced 1,200-job sample. Add `--full` to select the 288,000-job input. Both modes also run each original profiler or sprint.
- Run `python bench/verify.py RUN_DIRECTORY LOCAL_REPORT.json` after completion. Keep all local reports outside the checkout. This can also reconcile the original D1 run directories. It compares public source files and normalizes only the baseline manifest subset and sprint scope labels. It verifies output checksums, native binary digests against local evidence, oracle status hashes, witnesses, five repeats and medians. This is a consistency check, not signed build provenance. No engine rebuild is required.

Compare the two one-worker medians. Four workers are measured separately for Claude. Holds remain unsolved. The checker comes from the Claude branch and is checked against published status digests. Peak job commit covers the process tree and differs from working set. Each sample trial has a 300-second limit and each full trial a 3,600-second limit. See WORKLOADS.md for seeds and hashes.
