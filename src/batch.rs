//! Batch solver for `python -m rc13 run`: orders 0..=30, one process per batch.
//!
//! DEV-01 meaning is unchanged: find k vertices that contain no maximal 2- or
//! 3-clique of a K4-free graph. This solves the equivalent hitting problem
//! (delete at most n-k vertices so that no forbidden set survives) with
//! forced moves, two lower bounds and a delete/keep branch.

pub const MAX_BATCH_ORDER: usize = 30;
pub const MAX_BATCH_NODES: u64 = 1_000_000;
pub const DEFAULT_BUDGET: u64 = 100_000;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Outcome { Found(u32), Exhausted, HoldBudget, NotApplicable }

impl Outcome {
    pub fn name(self) -> &'static str {
        match self {
            Outcome::Found(_) => "FOUND",
            Outcome::Exhausted => "EXHAUSTED",
            Outcome::HoldBudget => "HOLD_BUDGET",
            Outcome::NotApplicable => "NOT_APPLICABLE",
        }
    }
}

type Adj = [u32; MAX_BATCH_ORDER];

fn below(n: usize) -> u32 { ((1_u64 << n) - 1) as u32 }

#[inline]
fn pop(m: &mut u32) -> usize {
    let i = m.trailing_zeros() as usize;
    *m &= *m - 1;
    i
}

enum Step { Found(u32), Fail, Hold }

/// Reusable working memory. `triples` is a stack: each search level appends
/// its own filtered copy and truncates it on return.
#[derive(Default)]
pub struct Solver { triples: Vec<u32>, nodes: u64, max: u64 }

impl Solver {
    pub fn new() -> Self { Self::default() }

    /// `adj` must be a symmetric adjacency table for vertices 0..n.
    pub fn solve(&mut self, n: usize, adj: &Adj, k: usize, budget: u64) -> (Outcome, u64) {
        assert!(n <= MAX_BATCH_ORDER && k <= n && budget <= MAX_BATCH_NODES);
        self.triples.clear();
        self.nodes = 0;
        self.max = budget;
        let mut pairs: Adj = [0; MAX_BATCH_ORDER];
        for a in 0..n {
            let mut later = adj[a] & !below(a + 1);
            while later != 0 {
                let b = pop(&mut later);
                let shared = adj[a] & adj[b];
                if shared == 0 {
                    pairs[a] |= 1 << b;
                    pairs[b] |= 1 << a;
                }
                let mut third = shared & !below(b + 1);
                while third != 0 {
                    let c = pop(&mut third);
                    if adj[c] & shared != 0 { return (Outcome::NotApplicable, 0); }
                    self.triples.push(1 << a | 1 << b | 1 << c);
                }
            }
        }
        let end = self.triples.len();
        let outcome = match self.search(below(n), 0, (n - k) as u32, pairs, 0, end) {
            Step::Found(set) => {
                let (mut rest, mut witness) = (set, 0);
                for _ in 0..k { witness |= 1 << pop(&mut rest); }
                Outcome::Found(witness)
            }
            Step::Fail => Outcome::Exhausted,
            Step::Hold => Outcome::HoldBudget,
        };
        (outcome, self.nodes)
    }

    /// `open`: undecided vertices. `kept`: chosen ones. `spare`: deletions left.
    /// Forbidden sets among open vertices: `pairs` and triples[start..end].
    fn search(&mut self, mut open: u32, mut kept: u32, mut spare: u32, mut pairs: Adj,
              start: usize, mut end: usize) -> Step {
        if self.nodes >= self.max { return Step::Hold; }
        self.nodes += 1;
        loop {
            // Drop triples that were hit, or that already contain a forbidden pair.
            let mut write = start;
            let mut tdeg = [0_u32; MAX_BATCH_ORDER];
            for read in start..end {
                let t = self.triples[read];
                if t & !open != 0 { continue; }
                let mut m = t;
                let (a, b) = (pop(&mut m), pop(&mut m));
                if pairs[a] & t != 0 || pairs[b] & t != 0 { continue; }
                self.triples[write] = t;
                write += 1;
                tdeg[a] += 1;
                tdeg[b] += 1;
                tdeg[m.trailing_zeros() as usize] += 1;
            }
            end = write;
            self.triples.truncate(end);

            let mut pair_ends = 0;
            let (mut best, mut best_score) = (0, 0);
            let mut degrees = [0_u32; MAX_BATCH_ORDER];
            let mut forced_delete = 0_u32;
            let mut lonely = 0_u32; // in exactly one forbidden set
            let mut m = open;
            while m != 0 {
                let v = pop(&mut m);
                let p = (pairs[v] & open).count_ones();
                pair_ends += p;
                let d = p + tdeg[v];
                degrees[v] = d;
                if d == 0 { kept |= 1 << v; open &= !(1 << v); continue; }
                if p > spare { forced_delete |= 1 << v; }
                if d == 1 { lonely |= 1 << v; }
                let score = 3 * p + 2 * tdeg[v];
                if score > best_score { best = v; best_score = score; }
            }
            let sets = pair_ends / 2 + (end - start) as u32;
            if sets == 0 { return Step::Found(kept | open); }
            if spare == 0 { return Step::Fail; }

            // Keeping v would need more deletions than remain, so v must go.
            if forced_delete != 0 {
                let c = forced_delete.count_ones();
                if c > spare { return Step::Fail; }
                spare -= c;
                open &= !forced_delete;
                continue;
            }
            // Deleting a vertex of one set is never better than deleting
            // another member of that set, so keep it.
            if lonely != 0 {
                let v = lonely.trailing_zeros() as usize;
                match self.keep(v, &mut open, &mut kept, &mut spare, &mut pairs, start, end) {
                    true => continue,
                    false => return Step::Fail,
                }
            }
            // Bound 1: the `spare` busiest vertices cannot hit every set.
            let mut sorted = degrees;
            sorted.sort_unstable_by(|a, b| b.cmp(a));
            if sorted[..(spare as usize).min(MAX_BATCH_ORDER)].iter().sum::<u32>() < sets {
                return Step::Fail;
            }
            // Bound 2: disjoint forbidden sets each need their own deletion.
            let (mut free, mut packed) = (open, 0);
            let mut m = open;
            while m != 0 {
                let v = pop(&mut m);
                if free & (1 << v) == 0 { continue; }
                let near = pairs[v] & free;
                if near != 0 {
                    free &= !(1 << v | 1 << near.trailing_zeros());
                    packed += 1;
                }
            }
            for &t in &self.triples[start..end] {
                if t & !free == 0 { free &= !t; packed += 1; }
            }
            if packed > spare { return Step::Fail; }

            // Branch: delete the busiest vertex, otherwise keep it.
            for i in start..end { let t = self.triples[i]; self.triples.push(t); }
            let child = self.triples.len();
            match self.search(open & !(1 << best), kept, spare - 1, pairs, end, child) {
                Step::Fail => (),
                done => return done,
            }
            self.triples.truncate(end);
            if !self.keep(best, &mut open, &mut kept, &mut spare, &mut pairs, start, end) {
                return Step::Fail;
            }
            if self.nodes >= self.max { return Step::Hold; }
            self.nodes += 1;
        }
    }

    /// Keep v: its pair partners must go and its triples become pairs.
    #[allow(clippy::too_many_arguments)]
    fn keep(&self, v: usize, open: &mut u32, kept: &mut u32, spare: &mut u32, pairs: &mut Adj,
            start: usize, end: usize) -> bool {
        let gone = pairs[v] & *open;
        let c = gone.count_ones();
        if c > *spare { return false; }
        *spare -= c;
        *open &= !(gone | 1 << v);
        *kept |= 1 << v;
        for &t in &self.triples[start..end] {
            if t & (1 << v) != 0 {
                let mut m = t & !(1 << v);
                let a = pop(&mut m);
                let b = m.trailing_zeros() as usize;
                pairs[a] |= 1 << b;
                pairs[b] |= 1 << a;
            }
        }
        true
    }
}

/// One decoded input line. `id` is the raw JSON text, copied through unchanged.
pub struct Job<'a> { pub id: &'a [u8], pub n: usize, pub k: usize, pub budget: u64, pub adj: Adj }

struct Json<'a> { b: &'a [u8], i: usize }

impl<'a> Json<'a> {
    fn space(&mut self) {
        while matches!(self.b.get(self.i), Some(b' ' | b'\t' | b'\r')) { self.i += 1; }
    }
    fn peek(&mut self) -> u8 { self.space(); self.b.get(self.i).copied().unwrap_or(0) }
    fn take(&mut self, c: u8) -> Result<(), String> {
        if self.peek() != c { return Err(format!("expected '{}' at column {}", c as char, self.i + 1)); }
        self.i += 1;
        Ok(())
    }
    fn uint(&mut self) -> Result<u64, String> {
        self.space();
        let s = self.i;
        let mut v = 0_u64;
        while let Some(c @ b'0'..=b'9') = self.b.get(self.i) {
            v = v.checked_mul(10).and_then(|v| v.checked_add((c - b'0') as u64)).ok_or("number too large")?;
            self.i += 1;
        }
        let bad_end = matches!(self.b.get(self.i), Some(b'.' | b'e' | b'E' | b'-' | b'+'));
        if s == self.i || bad_end || (self.i - s > 1 && self.b[s] == b'0') {
            return Err(format!("expected a whole number at column {}", s + 1));
        }
        Ok(v)
    }
    fn string(&mut self) -> Result<&'a [u8], String> {
        self.take(b'"')?;
        let s = self.i;
        loop {
            match self.b.get(self.i) {
                Some(b'"') => { self.i += 1; return Ok(&self.b[s..self.i - 1]); }
                Some(b'\\') if self.i + 1 < self.b.len() => self.i += 2,
                Some(c) if *c >= 0x20 => self.i += 1,
                _ => return Err("bad string".into()),
            }
        }
    }
    /// Raw id: a string or a plain number.
    fn id(&mut self) -> Result<&'a [u8], String> {
        self.space();
        let s = self.i;
        if self.peek() == b'"' { self.string()?; } else {
            if self.peek() == b'-' { self.i += 1; }
            self.uint().map_err(|_| "id must be a string or whole number".to_string())?;
        }
        Ok(&self.b[s..self.i])
    }
}

pub fn parse_job(line: &[u8]) -> Result<Job<'_>, String> {
    let mut j = Json { b: line, i: 0 };
    let (mut id, mut n, mut k, mut budget) = (None, None, None, None);
    let mut edges: Option<(Adj, usize)> = None; // table, highest vertex + 1
    j.take(b'{')?;
    loop {
        let key = j.string()?;
        j.take(b':')?;
        let repeated = match key {
            b"id" => id.replace(j.id()?).is_some(),
            b"n" => n.replace(j.uint()?).is_some(),
            b"k" => k.replace(j.uint()?).is_some(),
            b"budget" => budget.replace(j.uint()?).is_some(),
            b"edges" => {
                let (mut adj, mut top) = ([0_u32; MAX_BATCH_ORDER], 0);
                j.take(b'[')?;
                if j.peek() == b']' { j.i += 1; } else {
                    loop {
                        j.take(b'[')?;
                        let a = j.uint()?;
                        j.take(b',')?;
                        let b = j.uint()?;
                        j.take(b']')?;
                        if a >= b || b >= MAX_BATCH_ORDER as u64 { return Err("edges need 0 <= a < b < n".into()); }
                        let (a, b) = (a as usize, b as usize);
                        if adj[a] & (1 << b) != 0 { return Err("duplicate edge".into()); }
                        adj[a] |= 1 << b;
                        adj[b] |= 1 << a;
                        top = top.max(b + 1);
                        if j.peek() == b',' { j.i += 1; } else { j.take(b']')?; break; }
                    }
                }
                edges.replace((adj, top)).is_some()
            }
            other => return Err(format!("unknown key '{}'", String::from_utf8_lossy(other))),
        };
        if repeated { return Err("repeated key".into()); }
        if j.peek() == b',' { j.i += 1; } else { j.take(b'}')?; break; }
    }
    if j.peek() != 0 || j.i < line.len() { return Err("text after the job".into()); }
    let n = n.ok_or("missing n")?;
    let k = k.ok_or("missing k")?;
    let budget = budget.unwrap_or(DEFAULT_BUDGET);
    let (adj, top) = edges.ok_or("missing edges")?;
    if n > MAX_BATCH_ORDER as u64 { return Err("n must be 0..30".into()); }
    if k > n { return Err("k must be 0..n".into()); }
    if budget > MAX_BATCH_NODES { return Err("budget must be 0..1000000".into()); }
    if top as u64 > n { return Err("edges need 0 <= a < b < n".into()); }
    Ok(Job { id: id.ok_or("missing id")?, n: n as usize, k: k as usize, budget, adj })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn table(edges: &[(usize, usize)]) -> Adj {
        let mut adj = [0; MAX_BATCH_ORDER];
        for &(a, b) in edges { adj[a] |= 1 << b; adj[b] |= 1 << a; }
        adj
    }

    #[test]
    fn matches_dev01_search_on_every_graph_up_to_six() {
        let mut solver = Solver::new();
        for n in 0..=6_usize {
            let all: Vec<_> = (0..n).flat_map(|a| (a + 1..n).map(move |b| (a, b))).collect();
            for mask in 0..1_u32 << all.len() {
                let edges: Vec<_> = all.iter().enumerate().filter(|(i, _)| mask >> i & 1 == 1).map(|(_, &e)| e).collect();
                let old = crate::analyze(n, &edges).unwrap();
                for k in 0..=n {
                    let (new, nodes) = solver.solve(n, &table(&edges), k, 1_000);
                    match &old.maximal_23 {
                        None => assert_eq!((new, nodes), (Outcome::NotApplicable, 0)),
                        Some(sets) => match (crate::free_set(n, sets, k, 100_000).unwrap().status, new) {
                            (crate::Status::Exhausted, Outcome::Exhausted) => (),
                            (crate::Status::Found(_), Outcome::Found(w)) => {
                                assert_eq!(w.count_ones() as usize, k);
                                assert!(sets.iter().all(|s| s & !(w as u64) != 0));
                            }
                            other => panic!("n={n} k={k} edges={edges:?}: {other:?}"),
                        },
                    }
                }
            }
        }
    }

    #[test]
    fn full_order_and_budget() {
        let mut s = Solver::new();
        let matching: Vec<_> = (0..15).map(|i| (2 * i, 2 * i + 1)).collect();
        let adj = table(&matching);
        assert!(matches!(s.solve(30, &adj, 15, 1_000).0, Outcome::Found(_)));
        assert_eq!(s.solve(30, &adj, 16, 1_000).0, Outcome::Exhausted);
        assert_eq!(s.solve(30, &adj, 15, 0), (Outcome::HoldBudget, 0));
        assert_eq!(s.solve(30, &[0; 30], 30, 1).0, Outcome::Found(below(30)));
        assert_eq!(s.solve(0, &[0; 30], 0, 1).0, Outcome::Found(0));
    }

    #[test]
    fn strict_input() {
        let ok = parse_job(br#" {"id":"a\"b","n":3,"edges":[[0,1],[1,2]],"k":2,"budget":5} "#).unwrap();
        assert_eq!((ok.id, ok.n, ok.k, ok.budget), (&br#""a\"b""#[..], 3, 2, 5));
        for bad in [
            r#"{"id":1,"n":31,"edges":[],"k":1,"budget":1}"#, r#"{"id":1,"n":3,"edges":[],"k":4,"budget":1}"#,
            r#"{"id":1,"n":3,"edges":[[1,0]],"k":1,"budget":1}"#, r#"{"id":1,"n":3,"edges":[[0,3]],"k":1,"budget":1}"#,
            r#"{"id":1,"n":3,"edges":[[0,1],[0,1]],"k":1,"budget":1}"#, r#"{"id":1,"n":3,"edges":[],"k":1,"budget":1000001}"#,
            r#"{"id":1,"n":3.0,"edges":[],"k":1,"budget":1}"#, r#"{"id":1,"n":-3,"edges":[],"k":1,"budget":1}"#,
            r#"{"id":1,"n":3,"n":3,"edges":[],"k":1,"budget":1}"#, r#"{"id":1,"n":3,"edges":[],"budget":1}"#,
            r#"{"id":1,"n":3,"edges":[],"k":1,"budget":1} x"#, r#"{"id":null,"n":3,"edges":[],"k":1}"#, "{", "",
        ] { assert!(parse_job(bad.as_bytes()).is_err(), "{bad}"); }
    }
}
