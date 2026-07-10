"""
fluxds v0.1 -- full demo / how it works in code.

Run from the repo root (fluxds is installed editable):
    python examples/demo.py
"""

import time
from fluxds import (
    FluxModel, Order, UnsupportedOperation,
    recommend, swot, SlidingWindow, TieredLimiter,
)


def rule(t): print("\n" + "=" * 72 + f"\n{t}\n" + "=" * 72)


# =============================================================================
# A) DECLARE a structure. The metaclass compiles `flux:` once, at class time.
# =============================================================================
class Task(FluxModel):
    id: int
    priority: int

    class flux:
        order_by = "priority"      # what to extract by  (field or callable)
        order    = Order.MIN       # min-first
        index    = ("id",)         # O(1) lookup / delete / update by id


def a_basics():
    rule("A) push / peek / pop in order, O(1) lookup by index")
    q = Task.collection(source=[Task(id=i, priority=p)
                                for i, p in [(1, 5), (2, 2), (3, 9), (4, 1)]])
    print("len:", len(q), "| peek (min):", q.peek())
    print("lookup id=3:", q[3], "| 2 in q:", 2 in q, "| 99 in q:", 99 in q)
    print("drain in MIN order:", [t.priority for t in q])


def b_swap():
    rule("B) O(1) order swap: same data, flip the extraction end")
    q = Task.collection(source=[Task(id=i, priority=i) for i in range(1, 6)])
    print("min end:", q.peek().priority, end="  ")
    q.swap(Order.MAX)
    print("-> after swap, max end:", q.peek().priority)

    # prove it's O(1): swap time is flat as n grows
    for n in (1_000, 100_000, 1_000_000):
        big = Task.collection(source=(Task(id=i, priority=i) for i in range(n)))
        t0 = time.perf_counter()
        for _ in range(2000):
            big.swap(Order.MAX); big.swap(Order.MIN)
        ns = (time.perf_counter() - t0) / 4000 * 1e9
        print(f"  n={n:>9,}  ->  {ns:6.0f} ns per swap   (flat = O(1))")


def c_delete_update_bounded():
    rule("C) delete / update by index, and bounded keep-best eviction")
    q = Task.collection(source=[Task(id=i, priority=i) for i in range(5)])
    q.delete(0)                                  # remove id=0 (lazy in the heap)
    print("after delete(0), peek:", q.peek().priority, "| len:", len(q))
    q.update(4, priority=-1)                      # id=4 becomes the new min
    print("after update(4, -1), peek:", q.peek().priority, "| q[4]:", q[4])

    class Cap(FluxModel):
        v: int
        class flux:
            order_by = "v"; order = Order.MIN; index = ("v",); bounded = 3
    c = Cap.collection(source=[Cap(v=v) for v in [5, 1, 9, 2, 7]])
    print("bounded=3 over [5,1,9,2,7] keeps the 3 smallest:",
          sorted(t.v for t in c))


# =============================================================================
# D) A LEADERBOARD needs rank/top/around -> structure='sorted' (skip list)
# =============================================================================
class Entry(FluxModel):
    player: str
    score: int

    class flux:
        order_by = "score"
        order    = Order.MAX
        index    = ("player",)
        structure = "sorted"       # order-statistic backend


def d_leaderboard():
    rule("D) leaderboard: rank / top-k / around / re-rank on update")
    board = Entry.collection(source=[
        Entry(player=p, score=s) for p, s in
        [("alice", 50), ("bob", 90), ("cara", 30), ("dan", 70), ("eve", 10)]])
    print("top 3      :", [(e.player, e.score) for e in board.top(3)])
    print("rank(bob)  :", board.rank("bob"), "| rank(alice):", board.rank("alice"))
    print("around alice:", [(r, e.player) for r, e in board.around("alice", 1)])
    board.update("eve", score=100)
    print("eve -> 100 : new leader", board.peek().player, "rank", board.rank("eve"))


def e_capability_guard():
    rule("E) the honest guard: a heap physically can't rank() -> it tells you")
    q = Task.collection(source=[Task(id=1, priority=1)])
    try:
        q.rank(1)
    except UnsupportedOperation as e:
        print("rank() on a heap raised UnsupportedOperation:\n   ", e)


# =============================================================================
# F) THE COST-VECTOR ENGINE: swot a swap, and recommend a backend
# =============================================================================
def f_cost_vectors():
    rule("F) cost vectors: SWOT of a swap, and recommend() from a workload")
    swot("binary_heap", "skiplist")              # what swapping heap->skiplist trades
    recommend({"n": 100_000, "insert": 100_000,
               "rank_query": 1_000_000, "lookup_key": 1_000_000, "delete_key": 50_000})


# =============================================================================
# G) TWO LLD PROBLEMS that ARE fluxds primitives
# =============================================================================
class Payment(FluxModel):
    id: int
    amount: float
    due_ts: float

    class flux:
        order_by = "due_ts"; order = Order.MIN; index = ("id",)


def g_delayed_payments():
    rule("G) Delayed Payment System: a time-ordered queue, declared")
    q = Payment.collection(source=[
        Payment(id=101, amount=50, due_ts=30),
        Payment(id=102, amount=12, due_ts=10),
        Payment(id=104, amount=20, due_ts=10),
        Payment(id=103, amount=99, due_ts=50)])

    def process_due(now):
        out = []
        while len(q) and q.peek().due_ts <= now:
            out.append(q.pop())
        return out

    print("due at t=10:", [(p.id, p.amount) for p in process_due(10)])
    print("due at t=40:", [(p.id, p.amount) for p in process_due(40)])
    print("remaining  :", len(q))


def h_rate_limiter():
    rule("H) Rate limiter for an AI hub: sliding window + composed tiers")
    free = SlidingWindow(window=10, limit=3)
    for t, who in [(0, "alice"), (1, "alice"), (3, "alice"),
                   (4, "alice"), (12, "alice")]:
        ok = free.allow(who, now=t)
        print(f"  t={t:>2}s {who} -> {'ALLOW' if ok else 'DENY '}  (count {free.count(who, t)})")

    hub = TieredLimiter({
        "user":  (SlidingWindow(60, 100), lambda r: r["user"]),
        "model": (SlidingWindow(60, 2),   lambda r: r["model"]),   # gpt-4: 2/min
    })
    print("  tiered (model gpt-4 limit 2/min):")
    for t in range(3):
        ok = hub.allow({"user": "alice", "model": "gpt-4"}, now=t)
        print(f"    call {t+1} -> {'ALLOW' if ok else 'DENY (model tier exhausted)'}")


if __name__ == "__main__":
    a_basics()
    b_swap()
    c_delete_update_bounded()
    d_leaderboard()
    e_capability_guard()
    f_cost_vectors()
    g_delayed_payments()
    h_rate_limiter()
    print("\nfluxds v0.1 -- declare it, swap it, rank it, and let the cost vector choose.\n")
