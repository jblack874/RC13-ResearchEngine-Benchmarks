//! rc13-batch INPUT OUTPUT THREADS: JSON lines in, JSON lines out, input order kept.
//! Reads in blocks, so memory does not grow with file size. OUTPUT appears only
//! after every line succeeded. Prints one line of timing JSON on success.
use rc13_kernel::batch::{parse_job, Outcome, Solver};
use std::fs::File;
use std::io::{Read, Write};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Instant;

const BLOCK: usize = 4 << 20;
const PIECE: usize = 32 << 10;

#[derive(Default)]
struct Piece { out: Vec<u8>, jobs: u64, nodes: u64, lines: u64, error: Option<(u64, String)> }

fn work(text: &[u8], solver: &mut Solver) -> Piece {
    let mut p = Piece { out: Vec::with_capacity(text.len() / 4), ..Piece::default() };
    for line in text.split_inclusive(|&c| c == b'\n') {
        p.lines += 1;
        let line = line.strip_suffix(b"\n").unwrap_or(line);
        if line.iter().all(|c| matches!(c, b' ' | b'\t' | b'\r')) { continue; }
        let job = match parse_job(line) {
            Ok(job) => job,
            Err(e) => { p.error = Some((p.lines, e)); return p; }
        };
        let (outcome, nodes) = solver.solve(job.n, &job.adj, job.k, job.budget);
        p.out.extend_from_slice(b"{\"id\":");
        p.out.extend_from_slice(job.id);
        let _ = match outcome {
            Outcome::Found(w) => write!(p.out, ",\"status\":\"FOUND\",\"witness\":{w},\"nodes\":{nodes}}}\n"),
            other => write!(p.out, ",\"status\":\"{}\",\"witness\":null,\"nodes\":{nodes}}}\n", other.name()),
        };
        p.jobs += 1;
        p.nodes += nodes;
    }
    p
}

/// Cut at line ends into pieces of roughly PIECE bytes.
fn pieces(text: &[u8]) -> Vec<&[u8]> {
    let (mut v, mut rest) = (Vec::new(), text);
    while !rest.is_empty() {
        let from = PIECE.min(rest.len()) - 1;
        let cut = rest[from..].iter().position(|&c| c == b'\n').map_or(rest.len(), |i| from + i + 1);
        let (a, b) = rest.split_at(cut);
        v.push(a);
        rest = b;
    }
    v
}

fn run(input: &str, partial: &str, threads: usize) -> Result<String, String> {
    let begin = Instant::now();
    let mut file = File::open(input).map_err(|e| format!("cannot open input: {e}"))?;
    let mut out = File::create(partial).map_err(|e| format!("cannot create output: {e}"))?;
    let (mut jobs, mut nodes, mut lines, mut compute) = (0, 0, 0, 0.0);
    let mut buffer: Vec<u8> = Vec::new();
    let mut first = true;
    loop {
        let held = buffer.len();
        let got = (&mut file).take(BLOCK as u64).read_to_end(&mut buffer).map_err(|e| e.to_string())?;
        let last = got == 0;
        if first && buffer.starts_with(b"\xEF\xBB\xBF") { buffer.drain(..3); }
        first = false;
        let end = if last { buffer.len() } else {
            match buffer[held.min(buffer.len())..].iter().rposition(|&c| c == b'\n') {
                Some(i) => held.min(buffer.len()) + i + 1,
                None if buffer.len() > 8 * BLOCK => return Err("line too long".into()),
                None => continue,
            }
        };
        let t = Instant::now();
        let list = pieces(&buffer[..end]);
        let mut done: Vec<Option<Piece>> = Vec::new();
        done.resize_with(list.len(), || None);
        let next = AtomicUsize::new(0);
        let worker = || {
            let (mut solver, mut mine) = (Solver::new(), Vec::new());
            loop {
                let i = next.fetch_add(1, Ordering::Relaxed);
                if i >= list.len() { return mine; }
                mine.push((i, work(list[i], &mut solver)));
            }
        };
        std::thread::scope(|s| {
            let extra: Vec<_> = (1..threads.min(list.len())).map(|_| s.spawn(worker)).collect();
            let mut all = worker();
            for h in extra { all.extend(h.join().expect("worker stopped")); }
            for (i, p) in all { done[i] = Some(p); }
        });
        compute += t.elapsed().as_secs_f64();
        for p in done.into_iter().flatten() {
            if let Some((line, e)) = p.error { return Err(format!("line {}: {e}", lines + line)); }
            out.write_all(&p.out).map_err(|e| e.to_string())?;
            jobs += p.jobs;
            nodes += p.nodes;
            lines += p.lines;
        }
        buffer.drain(..end);
        if last { break; }
    }
    out.flush().map_err(|e| e.to_string())?;
    // Linux only: the parent's memory can leak into the exit report there.
    let peak = std::fs::read_to_string("/proc/self/status").ok()
        .and_then(|s| s.lines().find(|l| l.starts_with("VmHWM:"))?.split_whitespace().nth(1)?.parse::<u64>().ok());
    Ok(format!("{{\"self_peak_bytes\":{},\"jobs\":{jobs},\"nodes\":{nodes},\"threads\":{threads},\"compute_seconds\":{compute:.6},\"engine_seconds\":{:.6}}}",
        peak.map_or("null".into(), |k| (k * 1024).to_string()), begin.elapsed().as_secs_f64()))
}

fn main() {
    let a: Vec<String> = std::env::args().skip(1).collect();
    let threads = a.get(2).and_then(|t| t.parse::<usize>().ok()).filter(|t| (1..=256).contains(t));
    let (3, Some(threads)) = (a.len(), threads) else {
        eprintln!("usage: rc13-batch INPUT OUTPUT THREADS(1..256)");
        std::process::exit(2);
    };
    let partial = format!("{}.partial", a[1]);
    let result = run(&a[0], &partial, threads)
        .and_then(|s| std::fs::rename(&partial, &a[1]).map(|_| s).map_err(|e| format!("cannot finish output: {e}")));
    match result {
        Ok(stats) => println!("{stats}"),
        Err(e) => {
            let _ = std::fs::remove_file(&partial);
            eprintln!("RC13_ERROR: {e}");
            std::process::exit(2);
        }
    }
}
