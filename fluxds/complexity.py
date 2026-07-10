"""
fluxds.complexity -- the cost-vector engine.

A data structure is two cost vectors over its operations: TIME (an asymptotic
class + a kind: worst / amortized / expected) and SPACE. "Using" it is calling
ops; total cost = sum(count * op_cost). A swap is therefore a SWOT over two cost
vectors; recommend() solves for the cheapest vector given a workload.
"""

from __future__ import annotations
import math

# asymptotic class -> (rank for comparison, estimator f(n))
CLASS = {
    "O(1)":         (0, lambda n: 1.0),
    "O(log log n)": (1, lambda n: max(1.0, math.log2(math.log2(max(n, 4))))),
    "O(log n)":     (2, lambda n: math.log2(max(n, 2))),
    "O(sqrt n)":    (3, lambda n: math.sqrt(n)),
    "O(n)":         (4, lambda n: float(n)),
    "O(n log n)":   (5, lambda n: n * math.log2(max(n, 2))),
    "O(n^2)":       (6, lambda n: float(n) * n),
}


class Cost:
    def __init__(self, cls, kind="worst"):
        self.cls, self.kind = cls, kind
        self.rank, self.fn = CLASS[cls]

    def estimate(self, n):
        return self.fn(n)

    def __str__(self):
        return self.cls if self.kind == "worst" else f"{self.cls} ({self.kind})"


def W(c): return Cost(c, "worst")
def A(c): return Cost(c, "amortized")
def E(c): return Cost(c, "expected")


class Profile:
    def __init__(self, name, ops, space, note=""):
        self.name, self.ops, self.space, self.note = name, ops, space, note


CATALOG = {
    "array": Profile("array (unsorted)", {
        "insert": A("O(1)"), "extract_min": W("O(n)"), "peek_min": W("O(n)"),
        "lookup_key": W("O(n)"), "delete_key": W("O(n)"),
    }, space=W("O(n)"), note="cheapest memory, no structure"),

    "binary_heap": Profile("binary heap / DEPQ", {
        "insert": W("O(log n)"), "extract_min": W("O(log n)"), "peek_min": W("O(1)"),
        "delete_key": A("O(log n)"), "swap": W("O(1)"), "merge": W("O(n)"),
    }, space=W("O(n)"), note="great PQ; no rank/select; merge & decrease-key weak"),

    "skiplist": Profile("skip list (order-statistic)", {
        "insert": E("O(log n)"), "extract_min": W("O(1)"), "peek_min": W("O(1)"),
        "lookup_key": E("O(log n)"), "delete_key": E("O(log n)"),
        "rank_query": E("O(log n)"), "select": E("O(log n)"), "swap": W("O(1)"),
    }, space=W("O(n)"), note="ordered + rank/select; bounds are probabilistic"),

    "hash_index": Profile("hash index", {
        "insert": E("O(1)"), "lookup_key": E("O(1)"), "delete_key": E("O(1)"),
    }, space=W("O(n)"), note="O(1) lookup, but NO ordering at all"),

    "fenwick": Profile("fenwick tree (BIT)", {
        "insert": W("O(log n)"), "point_update": W("O(log n)"),
        "rank_query": W("O(log n)"), "range_sum": W("O(log n)"),
    }, space=W("O(n)"), note="prefix/rank/range queries; integer-indexable keys"),

    "binomial_heap": Profile("binomial heap", {
        "insert": W("O(log n)"), "extract_min": W("O(log n)"), "peek_min": W("O(log n)"),
        "decrease_key": W("O(log n)"), "merge": W("O(log n)"),
    }, space=W("O(n)"), note="mergeable, worst-case guarantees"),

    "fib_heap": Profile("fibonacci heap", {
        "insert": W("O(1)"), "extract_min": A("O(log n)"), "peek_min": W("O(1)"),
        "decrease_key": A("O(1)"), "merge": A("O(1)"),
    }, space=W("O(n)"), note="great asymptotics, HIGH constant factors & pointer overhead"),
}


def _parse_cost(s):
    """Parse 'O(log n) amortized' -> Cost. Class must be one of CLASS."""
    s = s.strip()
    i = s.find(")")
    if i < 0:
        raise ValueError(f"bad cost {s!r}; expected e.g. 'O(1)' or 'O(log n) amortized'")
    cls, kind = s[:i + 1], (s[i + 1:].strip() or "worst")
    if cls not in CLASS:
        raise ValueError(f"unknown class {cls!r}; choose from {sorted(CLASS)}")
    if kind not in ("worst", "amortized", "expected"):
        raise ValueError(f"unknown kind {kind!r}; use worst/amortized/expected")
    return Cost(cls, kind)


def register_profile(name, ops, space="O(n)", note=""):
    """Add a (custom) structure's declared cost vector to the CATALOG so
    recommend() and swot() can reason about it. `ops` maps op names (use the
    catalog's vocabulary: insert, extract_min, peek_min, lookup_key,
    delete_key, rank_query, ... or your own custom op names) to cost strings.
    """
    CATALOG[name] = Profile(
        name, {op: _parse_cost(c) for op, c in ops.items()},
        space=_parse_cost(space), note=note,
    )
    return CATALOG[name]


def swot(src, dst, *, show=True):
    """Strengths / Weaknesses / Opportunities / Threats of swapping src -> dst."""
    a, b = CATALOG[src], CATALOG[dst]
    S, Wk, O, T = [], [], [], []
    for op in sorted(set(a.ops) | set(b.ops)):
        ca, cb = a.ops.get(op), b.ops.get(op)
        if ca and cb:
            if cb.rank < ca.rank:
                S.append(f"{op}: {ca} -> {cb}")
            elif cb.rank > ca.rank:
                Wk.append(f"{op}: {ca} -> {cb}")
            if cb.kind != "worst" and ca.kind == "worst":
                T.append(f"{op} is now {cb.kind}, not worst-case (latency spikes)")
        elif cb and not ca:
            O.append(f"{op}: gained at {cb}")
        elif ca and not cb:
            T.append(f"{op}: LOST (was {ca})")
    if b.space.rank > a.space.rank:
        T.append(f"space: {a.space} -> {b.space}")
    if "high constant" in b.note.lower():
        T.append(f"constant factors: {b.note}")

    result = {"strengths": S, "weaknesses": Wk, "opportunities": O, "threats": T}
    if show:
        print(f"\nSWOT  {a.name}  =>  {b.name}\n" + "-" * 60)
        for title, items in (("STRENGTHS", S), ("WEAKNESSES", Wk),
                             ("OPPORTUNITIES", O), ("THREATS", T)):
            print(f"  {title}:")
            for it in (items or ["(none)"]):
                print(f"    - {it}")
    return result


def recommend(workload, candidates=None, *, show=True):
    """Rank candidate structures by analytic cost for a given op-mix.

    workload = {"n": N, "<op>": call_count, ...}  using CATALOG op names.
    """
    n = workload["n"]
    needed = {op for op in workload if op != "n"}
    rows = []
    for name in (candidates or CATALOG):
        p = CATALOG[name]
        if not needed <= set(p.ops):
            rows.append((name, None, needed - set(p.ops)))
            continue
        total = sum(cnt * p.ops[op].estimate(n) for op, cnt in workload.items() if op != "n")
        rows.append((name, total, None))

    served = sorted([r for r in rows if r[1] is not None], key=lambda r: r[1])
    best = served[0][1] if served else 1.0

    if show:
        ops = ", ".join(f"{k}x{v:,}" for k, v in workload.items() if k != "n")
        print(f"\nRECOMMEND for n={n:,}  ops={ops}\n" + "-" * 60)
        for name, total, _ in served:
            print(f"  {total / best:6.1f}x  {CATALOG[name].name:<26}  (~{total:,.0f} units)")
        for name, total, missing in rows:
            if total is None:
                print(f"    --    {CATALOG[name].name:<26}  cannot serve: {', '.join(sorted(missing))}")
    return [(name, total) for name, total, _ in served]
