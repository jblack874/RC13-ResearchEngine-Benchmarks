//! Serial line protocol. Exactly one native process per input batch.
//! JSON parsing and opaque ID round trips are delegated to Python's stdlib.
use rc13_kernel::{analyze_batch, free_set_batch, SearchResult, Status, BATCH_MAX_ORDER, MAX_NODES};
use std::io::{self, BufRead, Write};
use std::time::{Duration, Instant};

fn parse<T: std::str::FromStr>(tokens: &mut std::str::SplitWhitespace<'_>) -> Result<T, String> {
    tokens.next().ok_or_else(|| "missing token".to_string())?
        .parse().map_err(|_| "invalid token".into())
}

#[derive(Debug)]
struct Job { n: usize, k: usize, budget: u64, edges: Vec<(usize, usize)> }

fn parse_job(line: &str) -> Result<Job, String> {
    let mut t = line.split_whitespace();
    let n: usize = parse(&mut t)?;
    let k: usize = parse(&mut t)?;
    let budget: u64 = parse(&mut t)?;
    let m: usize = parse(&mut t)?;
    if n > BATCH_MAX_ORDER || k > n || budget > MAX_NODES || m > n * n.saturating_sub(1) / 2 {
        return Err("bounds".into());
    }
    let mut edges = Vec::with_capacity(m);
    for _ in 0..m { edges.push((parse(&mut t)?, parse(&mut t)?)); }
    if t.next().is_some() { return Err("trailing input".into()); }
    Ok(Job { n, k, budget, edges })
}

fn solve(job: &Job, profile: bool, analysis: &mut Duration, search: &mut Duration) -> Result<SearchResult, String> {
    let tick = profile.then(Instant::now);
    let graph = analyze_batch(job.n, &job.edges)?;
    if let Some(t) = tick { *analysis += t.elapsed(); }
    let tick = profile.then(Instant::now);
    let result = match &graph.maximal_23 {
        Some(e) => free_set_batch(job.n, e, job.k, job.budget)?,
        None => SearchResult { status: Status::NotApplicable, nodes: 0 },
    };
    if let Some(t) = tick { *search += t.elapsed(); }
    Ok(result)
}

fn write_result(mut out: impl Write, result: &SearchResult) -> io::Result<()> {
    let (status, witness) = match result.status {
        Status::Found(w) => ("FOUND", w.to_string()),
        Status::Exhausted => ("EXHAUSTED", "null".into()),
        Status::HoldBudget => ("HOLD_BUDGET", "null".into()),
        Status::NotApplicable => ("NOT_APPLICABLE", "null".into()),
    };
    writeln!(out, "{{\"status\":\"{}\",\"witness\":{},\"nodes\":{}}}", status, witness, result.nodes)
}

fn process(mut input: impl BufRead, mut out: impl Write, profile: bool) -> Result<(), String> {
    let mut line = String::new();
    input.read_line(&mut line).map_err(|e| e.to_string())?;
    if line.trim_end() != "RC13_BATCH_V1" { return Err("invalid batch protocol".into()); }
    let mut analysis = Duration::ZERO;
    let mut search = Duration::ZERO;
    let mut count = 0_u64;
    let mut nodes = 0_u64;
    loop {
        line.clear();
        if input.read_line(&mut line).map_err(|e| e.to_string())? == 0 { break; }
        count += 1;
        if line.len() > 8192 { return Err(format!("job {} too long", count)); }
        let job = parse_job(&line).map_err(|e| format!("job {}: {}", count, e))?;
        let result = solve(&job, profile, &mut analysis, &mut search).map_err(|e| format!("job {}: {}", count, e))?;
        nodes += result.nodes;
        write_result(&mut out, &result).map_err(|e| e.to_string())?;
    }
    out.flush().map_err(|e| e.to_string())?;
    if profile {
        eprintln!("{{\"jobs\":{},\"nodes\":{},\"analysis_ns\":{},\"search_ns\":{}}}",
            count, nodes, analysis.as_nanos(), search.as_nanos());
    }
    Ok(())
}

pub fn run(profile: bool) -> Result<(), String> {
    process(io::stdin().lock(), io::BufWriter::new(io::stdout().lock()), profile)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn batch_order_and_statuses() {
        let input = b"RC13_BATCH_V1\n30 30 1 0\n30 30 100 1 0 29\n30 1 0 0\n4 2 0 6 0 1 0 2 0 3 1 2 1 3 2 3\n";
        let mut out = Vec::new();
        process(&input[..], &mut out, false).unwrap();
        let text = String::from_utf8(out).unwrap();
        assert_eq!(text, "{\"status\":\"FOUND\",\"witness\":1073741823,\"nodes\":1}\n{\"status\":\"EXHAUSTED\",\"witness\":null,\"nodes\":3}\n{\"status\":\"HOLD_BUDGET\",\"witness\":null,\"nodes\":0}\n{\"status\":\"NOT_APPLICABLE\",\"witness\":null,\"nodes\":0}\n");
    }
    #[test]
    fn bad_lines_and_empty() {
        for line in ["31 1 1 0", "30 31 1 0", "30 1 1000001 0", "30 1 1 1 0", "30 1 1 1 0 30", "30 1 1 2 0 1 0 1", "30 1 1 0 x"] {
            let input = format!("RC13_BATCH_V1\n{}\n", line);
            assert!(process(input.as_bytes(), Vec::new(), false).is_err(), "{}", line);
        }
        let mut out = Vec::new();
        process(&b"RC13_BATCH_V1\n"[..], &mut out, false).unwrap();
        assert!(out.is_empty());
    }
    #[test]
    fn legacy_bounds_preserved() {
        assert!(rc13_kernel::analyze(21, &[]).is_err());
        assert!(rc13_kernel::free_set(21, &[], 1, 1).is_err());
        assert!(analyze_batch(30, &[]).is_ok());
        assert!(analyze_batch(31, &[]).is_err());
    }
}
