# RC13 | ChatGPT Delivery 1

Serial JSONL batches for 0–30 vertices. DEV-01 APIs retain their 20-vertex limit.

After building, run `python -m rc13 run --input fixtures/jobs.jsonl --output results.jsonl --threads 1` and `python profile_batch.py`. Only one worker is supported.

Use Python 3.10+ and a native Rust toolchain with a system linker. Run `python start.py` from this directory to build offline and execute the acceptance tests. Use `python -m rc13 demo` after a successful build.
