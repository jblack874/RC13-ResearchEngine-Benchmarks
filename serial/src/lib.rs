//! RC13-DEV-01: generic graph primitives, deliberately limited to synthetic n<=20.
//! No RC12 target orders, solver, historical replay, or production claim.
use std::collections::HashSet;

pub const MAX_ORDER: usize = 20;
pub const BATCH_MAX_ORDER: usize = 30;
pub const MAX_NODES: u64 = 1_000_000;

#[derive(Debug, PartialEq, Eq)]
pub struct GraphStats {
    pub degrees: Vec<u32>,
    pub triangle_counts: Vec<u32>,
    pub triangles: Vec<u64>,
    pub support: Vec<(usize, usize, u32)>,
    pub k4_free: bool,
    pub maximal_23: Option<Vec<u64>>,
}
fn bit(i: usize) -> u64 { 1_u64 << i }
fn bits(mut mask: u64) -> impl Iterator<Item = usize> {
    std::iter::from_fn(move || {
        if mask == 0 { return None; }
        let i = mask.trailing_zeros() as usize;
        mask &= mask - 1;
        Some(i)
    })
}
pub fn analyze(n: usize, edges: &[(usize, usize)]) -> Result<GraphStats, String> {
    if n > MAX_ORDER { return Err("order outside synthetic scope (0..20)".into()); }
    analyze_batch(n, edges)
}

/// Extended graph analysis, used only by the batch protocol.
pub fn analyze_batch(n: usize, edges: &[(usize, usize)]) -> Result<GraphStats, String> {
    if n > BATCH_MAX_ORDER { return Err("order outside batch scope (0..30)".into()); }
    let mut adj = vec![0_u64; n];
    let mut sorted = edges.to_vec();
    sorted.sort_unstable();
    for &(a,b) in &sorted {
        if a >= b || b >= n || adj[a] & bit(b) != 0 {
            return Err("invalid or duplicate edge; require 0 <= a < b < n".into());
        }
        adj[a] |= bit(b);
        adj[b] |= bit(a);
    }
    let mut out = GraphStats {
        degrees: adj.iter().map(|m| m.count_ones()).collect(),
        triangle_counts: vec![0;n], triangles: vec![], support: vec![],
        k4_free: true, maximal_23: None,
    };
    for &(a,b) in &sorted {
        let shared = adj[a] & adj[b];
        out.support.push((a,b,shared.count_ones()));
        for c in bits(shared).filter(|&c| c > b) {
            out.triangles.push(bit(a)|bit(b)|bit(c));
            for v in [a,b,c] { out.triangle_counts[v]+=1; }
            if adj[c] & shared != 0 { out.k4_free = false; }
        }
    }
    out.triangles.sort_unstable();
    if out.k4_free {
        let mut maximal = out.triangles.clone();
        for &(a,b,s) in &out.support {
            if s == 0 { maximal.push(bit(a)|bit(b)); }
        }
        maximal.sort_unstable();
        out.maximal_23=Some(maximal);
    }
    Ok(out)
}

#[derive(Debug, PartialEq, Eq)]
pub enum Status { Found(u64), Exhausted, HoldBudget, NotApplicable }
#[derive(Debug, PartialEq, Eq)]
pub struct SearchResult { pub status: Status, pub nodes: u64 }

// A complete branching algorithm: any feasible subset must omit at least one
// vertex of each retained forbidden hyperedge. Memoize only fully ruled-out states.
pub fn free_set(n: usize, edges: &[u64], k: usize, max_nodes: u64) -> Result<SearchResult, String> {
    if n > MAX_ORDER { return Err("invalid search bounds".into()); }
    free_set_batch(n, edges, k, max_nodes)
}

/// Identical search and node accounting with the extended batch order bound.
pub fn free_set_batch(n: usize, edges: &[u64], k: usize, max_nodes: u64) -> Result<SearchResult, String> {
    if n > BATCH_MAX_ORDER || k > n || max_nodes > MAX_NODES { return Err("invalid search bounds".into()); }
    let all = (1_u64 << n)-1;
    if edges.iter().any(|&e| e & !all != 0) { return Err("hyperedge outside universe".into()); }
    let mut forbidden = edges.to_vec();
    forbidden.sort_unstable_by_key(|e| (e.count_ones(),*e));
    forbidden.dedup();
    struct State<'a> { forbidden: &'a [u64], k: usize, max: u64, nodes: u64, failed: HashSet<u64> }
    fn search(s: u64, state: &mut State<'_>) -> Status {
        if state.nodes >= state.max { return Status::HoldBudget; }
        state.nodes += 1;
        if (s.count_ones() as usize) < state.k || state.failed.contains(&s) { return Status::Exhausted; }
        let e = state.forbidden.iter().copied().find(|e| e & s == *e);
        match e {
            None => Status::Found(bits(s).take(state.k).fold(0, |m,i| m|bit(i))),
            Some(0) => Status::Exhausted,
            Some(e) => {
                for v in bits(e) {
                    match search(s & !bit(v),state) {
                        Status::Exhausted => (),
                        result => return result,
                    }
                }
                state.failed.insert(s);
                Status::Exhausted
            }
        }
    }
    let mut state=State{forbidden:&forbidden,k,max:max_nodes,nodes:0,failed:HashSet::new()};
    let status=search(all,&mut state);
    Ok(SearchResult{status,nodes:state.nodes})
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn triangle_and_edge() {
        let g=analyze(5,&[(0,1),(0,2),(1,2),(3,4)]).unwrap();
        assert_eq!(g.degrees,vec![2,2,2,1,1]);
        assert_eq!(g.triangle_counts,vec![1,1,1,0,0]);
        assert_eq!(g.triangles,vec![7]);
        assert_eq!(g.maximal_23,Some(vec![7,24]));
    }
    #[test]
    fn k4_and_invalid() {
        let g=analyze(4,&[(0,1),(0,2),(0,3),(1,2),(1,3),(2,3)]).unwrap();
        assert!(!g.k4_free);
        assert!(g.maximal_23.is_none());
        for e in [vec![(0,0)],vec![(1,0)],vec![(0,4)],vec![(0,1),(0,1)]] {
            assert!(analyze(4,&e).is_err());
        }
        assert!(analyze(21,&[]).is_err());
    }
    #[test]
    fn bounded_search() {
        let e=[7,24];
        assert_eq!(free_set(5,&e,4,100).unwrap().status,Status::Exhausted);
        assert!(matches!(free_set(5,&e,3,100).unwrap().status,Status::Found(_)));
        assert_eq!(free_set(5,&e,3,0).unwrap().status,Status::HoldBudget);
        assert_eq!(free_set(0,&[],0,1).unwrap().status,Status::Found(0));
        assert_eq!(free_set(0,&[0],0,1).unwrap().status,Status::Exhausted);
        assert!(free_set(3,&[8],1,100).is_err());
    }
}
