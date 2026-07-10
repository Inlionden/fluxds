"""
fluxds v0.1 showcase -- run:  python examples/showcase.py
(from the repo root, so `import fluxds` resolves)
"""

from fluxds import FluxModel, Order, recommend


def rule(t): print("\n" + "=" * 70 + f"\n{t}\n" + "=" * 70)


# --- 1. priority queue with an O(1) min<->max swap ---------------------------
class Task(FluxModel):
    id: int
    priority: int
    class flux:
        order_by = "priority"
        order = Order.MIN
        index = ("id",)


def demo_task():
    rule("1) Declare a priority queue; extract in order; flip min<->max in O(1)")
    q = Task.collection(source=[Task(id=i, priority=p)
                                for i, p in [(1, 5), (2, 2), (3, 9), (4, 1)]])
    print("peek (min):", q.peek(), "| lookup id=3:", q[3])
    q.swap(Order.MAX)
    print("after O(1) swap to MAX, peek:", q.peek())
    q.swap(Order.MIN)
    print("drain in MIN order:", [t.priority for t in q])


# --- 2. leaderboard: rank / top-k / around (order-statistic backend) ---------
class Entry(FluxModel):
    player: str
    score: int
    class flux:
        order_by = "score"
        order = Order.MAX
        index = ("player",)
        structure = "sorted"        # asks for rank/top/around


def demo_leaderboard():
    rule("2) Leaderboard with rank / top / around (structure='sorted')")
    board = Entry.collection(source=[
        Entry(player=p, score=s) for p, s in
        [("alice", 50), ("bob", 90), ("cara", 30), ("dan", 70), ("eve", 10)]])
    print("top 3   :", [(e.player, e.score) for e in board.top(3)])
    print("rank bob:", board.rank("bob"), "| rank alice:", board.rank("alice"))
    print("around alice (+/-1):", [(r, e.player) for r, e in board.around("alice", 1)])
    board.update("eve", score=100)          # in-place update re-ranks
    print("after eve->100, new leader:", board.peek().player, "rank:", board.rank("eve"))


# --- 3. let the cost-vector engine pick the backend --------------------------
def demo_recommend():
    rule("3) Let the analysis tell you which backend to ship")
    print("Workload = leaderboard (lots of rank queries + updates):")
    recommend({"n": 100_000, "insert": 100_000, "rank_query": 1_000_000,
               "lookup_key": 1_000_000, "delete_key": 50_000})


if __name__ == "__main__":
    demo_task()
    demo_leaderboard()
    demo_recommend()
    print("\nfluxds v0.1 -- declare it, swap it, and let the cost vector choose.\n")
