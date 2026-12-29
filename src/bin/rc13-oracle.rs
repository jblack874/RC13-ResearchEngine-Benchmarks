//! Independent checker. Shares no code with the solver and does not use the crate.
//! stdin: "n m a b a b ..." per line. stdout: "-1" if the graph has a K4,
//! otherwise the size of the largest vertex set holding no maximal 2/3-clique.
//! Method: add vertices one at a time, testing the definition directly.
use std::io::Read;

struct G { n: usize, near: Vec<Vec<bool>>, lone: Vec<Vec<bool>>, best: usize }

fn grow(g: &mut G, v: usize, chosen: &mut Vec<usize>) {
    if v == g.n { g.best = g.best.max(chosen.len()); return; }
    if chosen.len() + (g.n - v) <= g.best { return; }
    let lone_edge = chosen.iter().any(|&u| g.lone[u][v]);
    let triangle = || {
        let nb: Vec<usize> = chosen.iter().copied().filter(|&u| g.near[u][v]).collect();
        nb.iter().enumerate().any(|(i, &a)| nb[i + 1..].iter().any(|&b| g.near[a][b]))
    };
    if !lone_edge && !triangle() {
        chosen.push(v);
        grow(g, v + 1, chosen);
        chosen.pop();
    }
    grow(g, v + 1, chosen);
}

fn main() {
    let mut text = String::new();
    std::io::stdin().read_to_string(&mut text).expect("input");
    let mut out = String::new();
    for line in text.lines() {
        let v: Vec<usize> = line.split_whitespace().map(|x| x.parse().expect("number")).collect();
        let n = v[0];
        assert!(n <= 30 && v.len() == 2 + 2 * v[1]);
        let mut near = vec![vec![false; n]; n];
        for e in v[2..].chunks(2) { near[e[0]][e[1]] = true; near[e[1]][e[0]] = true; }
        let mut lone = vec![vec![false; n]; n];
        let mut k4 = false;
        for a in 0..n { for b in 0..n { if near[a][b] {
            let both: Vec<usize> = (0..n).filter(|&c| near[a][c] && near[b][c]).collect();
            lone[a][b] = both.is_empty();
            k4 |= both.iter().any(|&c| both.iter().any(|&d| near[c][d]));
        }}}
        if k4 { out.push_str("-1\n"); continue; }
        let mut g = G { n, near, lone, best: 0 };
        grow(&mut g, 0, &mut Vec::new());
        out.push_str(&format!("{}\n", g.best));
    }
    print!("{out}");
}
