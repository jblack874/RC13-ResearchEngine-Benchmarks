//! Versioned text input and machine-readable JSON output. Standard library only.
use rc13_kernel::{analyze,free_set,Status,SearchResult,MAX_NODES,MAX_ORDER};
use std::io::{self,Read};

fn run() -> Result<(),String> {
    let mut input=String::new();
    io::stdin().take(8193).read_to_string(&mut input).map_err(|e|e.to_string())?;
    if input.len()>8192 { return Err("input too large".into()); }
    let mut tokens=input.split_whitespace();
    if tokens.next()!=Some("RC13_GRAPH_V1") { return Err("invalid protocol".into()); }
    fn parse<T:std::str::FromStr>(tokens:&mut std::str::SplitWhitespace<'_>) -> Result<T,String> {
        tokens.next().ok_or_else(||"missing token".to_string())?.parse().map_err(|_|"invalid token".into())
    }
    let n:usize=parse(&mut tokens)?;
    let k:usize=parse(&mut tokens)?;
    let budget:u64=parse(&mut tokens)?;
    let m:usize=parse(&mut tokens)?;
    if n>MAX_ORDER || k>n || budget>MAX_NODES || m>n*n.saturating_sub(1)/2 { return Err("bounds".into()); }
    let mut edges=Vec::with_capacity(m);
    for _ in 0..m { edges.push((parse(&mut tokens)?,parse(&mut tokens)?)); }
    if tokens.next().is_some() { return Err("trailing input".into()); }
    let g=analyze(n,&edges)?;
    let result=match &g.maximal_23 {
        Some(e)=>free_set(n,e,k,budget)?,
        None=>SearchResult{status:Status::NotApplicable,nodes:0},
    };
    let (status,witness)=match result.status {
        Status::Found(w)=>("FOUND",w.to_string()),
        Status::Exhausted=>("EXHAUSTED","null".into()),
        Status::HoldBudget=>("HOLD_BUDGET","null".into()),
        Status::NotApplicable=>("NOT_APPLICABLE","null".into()),
    };
    let support:Vec<[u64;3]>=g.support.iter().map(|&(a,b,s)|[a as u64,b as u64,s as u64]).collect();
    let maximal=g.maximal_23.map(|e|format!("{:?}",e)).unwrap_or_else(||"null".into());
    println!("{{\"schema\":\"rc13.graph.v1\",\"backend\":\"rust\",\"n\":{},\"degrees\":{:?},\"triangle_counts\":{:?},\"triangles\":{:?},\"support\":{:?},\"k4_free\":{},\"maximal_23\":{},\"status\":\"{}\",\"witness\":{},\"nodes\":{}}}",
        n,g.degrees,g.triangle_counts,g.triangles,support,g.k4_free,maximal,status,witness,result.nodes);
    Ok(())
}
mod batch;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let result = match args.as_slice() {
        [] => run(),
        [arg] if arg == "--batch" => batch::run(false),
        [arg] if arg == "--profile-batch" => batch::run(true),
        _ => Err("unknown argument".into()),
    };
    if let Err(e)=result { eprintln!("RC13_ERROR: {}",e); std::process::exit(2); }
}
