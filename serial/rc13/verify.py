"""Differential gate: new deterministic fixtures, independent brute force, no predecessor execution."""
from itertools import combinations
import random
from .reference import graph_reference, brute_force, validate
from .native import run_native

def cases():
    # Every graph on 0..4 vertices; varied k; then reproducible sparse/dense graphs.
    for n in range(5):
        possible=list(combinations(range(n),2))
        for mask in range(1<<len(possible)):
            edges=[e for j,e in enumerate(possible) if mask & (1<<j)]
            for k in range(n+1):
                yield n,edges,k,100_000
    r=random.Random(13001)
    for n in range(5,11):
        for density in (0.15,0.4,0.8):
            for _ in range(3):
                edges=[e for e in combinations(range(n),2) if r.random()<density]
                yield n,edges,r.randrange(n+1),100_000

def compare(n,edges,k,budget):
    expected=graph_reference(n,edges,k,budget)
    actual=run_native(n,edges,k,budget)
    for key,value in expected.items():
        if actual.get(key)!=value:
            raise AssertionError(f"{key}: {actual.get(key)} != {value} for {(n,edges,k)}")
    nodes=actual.get("nodes")
    if type(nodes) is not int or not 0<=nodes<=budget:
        raise AssertionError("node budget violated")
    status=actual.get("status")
    witness=actual.get("witness")
    if not expected["k4_free"]:
        if (status,witness,nodes)!=("NOT_APPLICABLE",None,0):
            raise AssertionError("K4-free scope must fail closed")
    elif budget==0:
        if (status,witness,nodes)!=("HOLD_BUDGET",None,0):
            raise AssertionError("zero budget must hold")
    else:
        e=expected["maximal_23"]
        oracle=brute_force(n,e,k)
        if oracle is None:
            if status!="EXHAUSTED" or witness is not None:
                raise AssertionError("exhaustion mismatch")
        else:
            if status!="FOUND" or type(witness) is not int or not 0<=witness<1<<n or witness.bit_count()!=k or any(witness & h==h for h in e):
                raise AssertionError("invalid/missing witness")
    return actual

def run_gate():
    count=0
    for args in cases():
        compare(*args)
        count+=1
    compare(5,[(0,1),(0,2),(1,2),(3,4)],3,0)
    count+=1
    return {"status":"PASS","synthetic_differential_cases":count,
            "scope":"RC13-DEV-01 only; RC12 holds unchanged"}
