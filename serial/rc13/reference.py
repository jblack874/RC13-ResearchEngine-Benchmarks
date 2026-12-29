"""Fresh independent set/combinations oracle. Never imports or runs RC12."""
from itertools import combinations

MAX_ORDER = 20
MAX_NODES = 1_000_000

def validate(n, edges, k, budget):
    return _validate(n, edges, k, budget, MAX_ORDER)

def _validate(n, edges, k, budget, max_order):
    if type(n) is not int or not 0 <= n <= max_order:
        raise ValueError(f"synthetic order must be 0..{max_order}")
    if type(k) is not int or not 0 <= k <= n:
        raise ValueError("invalid target cardinality")
    if type(budget) is not int or not 0 <= budget <= MAX_NODES:
        raise ValueError("invalid node budget")
    pairs = set()
    for e in edges:
        if not isinstance(e, (list, tuple)) or len(e) != 2:
            raise ValueError("invalid edge shape")
        a, b = e
        if type(a) is not int or type(b) is not int or not 0 <= a < b < n or (a,b) in pairs:
            raise ValueError("invalid or duplicate edge")
        pairs.add((a,b))
    return sorted(pairs)

def graph_reference(n, edges, k=0, budget=MAX_NODES):
    return _graph_reference(n, edges, k, budget, MAX_ORDER)

def graph_reference_batch(n, edges, k=0, budget=MAX_NODES):
    """Independent combinations oracle with the batch-only order bound."""
    return _graph_reference(n, edges, k, budget, 30)

def _graph_reference(n, edges, k, budget, max_order):
    pairs = set(_validate(n, edges, k, budget, max_order))
    def clique(vs):
        return all(e in pairs for e in combinations(vs,2))
    def bitmask(vs):
        return sum(1 << i for i in vs)
    triangles = [vs for vs in combinations(range(n),3) if clique(vs)]
    support = [[a,b,sum(tuple(sorted((a,c))) in pairs and tuple(sorted((b,c))) in pairs
                       for c in range(n) if c not in (a,b))] for a,b in sorted(pairs)]
    k4_free = not any(clique(vs) for vs in combinations(range(n),4))
    maximal = sorted([bitmask(t) for t in triangles]+[bitmask((a,b)) for a,b,s in support if not s]) if k4_free else None
    return {"n":n,"degrees":[sum(v in e for e in pairs) for v in range(n)],
            "triangle_counts":[sum(v in t for t in triangles) for v in range(n)],
            "triangles":sorted(bitmask(t) for t in triangles),"support":support,
            "k4_free":k4_free,"maximal_23":maximal}

def brute_force(n, forbidden, k):
    """Independent exhaustive oracle for newly generated small fixtures only."""
    for vs in combinations(range(n),k):
        w = sum(1 << i for i in vs)
        if all(w & e != e for e in forbidden):
            return w
    return None
