"""
fluxds custom-DS demo -- solving problems straight off the curated LLD list by
SUBCLASSING a backend, not by fluxds shipping prebuilt components.

The thesis: the mechanics differ per problem (~25 lines each), but the
surroundings (keyed lookup, size cap, eviction, update, swap, cost analysis)
are identical every time -- and fluxds provides those once.

Problems solved here, all from the list:
  1. LRU Cache                 -> custom LRUBackend (recency-ordered dict)
  2. Min Max Stack             -> custom stack backend with `provides` ops
  3. Stock Price Fluctuation   -> NO custom code at all: declare + update + O(1) swap
  4. Number of Recent Calls    -> SlidingWindow one-liner

Run:  python examples/lld_custom_demo.py
"""

import itertools
from collections import OrderedDict

from fluxds import FluxModel, Order, Backend, register_backend, recommend, SlidingWindow


def rule(t): print("\n" + "=" * 72 + f"\n{t}\n" + "=" * 72)


# =============================================================================
# 1) LRU CACHE -- the #1 problem on the list.
#    The only genuinely new mechanics: a recency-ordered dict. ~25 lines.
#    Everything else (key index, capacity eviction, touch-on-access) is reused.
# =============================================================================

@register_backend("lru", costs={
    "insert": "O(1)", "extract_min": "O(1)", "peek_min": "O(1)",
    "lookup_key": "O(1)", "delete_key": "O(1)",
}, note="recency-ordered; 'best' = least recently used; ordering is recency not key")
class LRUBackend(Backend):
    caps = frozenset({"extract", "peek", "remove"})

    def __init__(self):
        self.d = OrderedDict()                 # handle -> item, oldest first
        self._uid = itertools.count()

    def insert(self, key, item):
        uid = next(self._uid)
        self.d[uid] = item                     # new entries are most-recent
        return uid

    def pop_best(self):                        # least recently used
        if not self.d:
            return None
        _, item = self.d.popitem(last=False)
        return item

    def pop_worst(self):                       # capacity eviction: same LRU end
        return self.pop_best()

    def peek_best(self):
        return next(iter(self.d.values())) if self.d else None

    def remove(self, handle):
        return self.d.pop(handle, None) is not None

    def __len__(self):
        return len(self.d)


class CacheEntry(FluxModel):
    key: str
    value: int

    class flux:
        index = ("key",)
        bounded = 2                            # LeetCode's classic capacity-2 test
        structure = "lru"                      # <- the custom backend, by name


def demo_lru():
    rule("1) LRU CACHE  (custom backend, capacity 2 -- the classic test sequence)")
    cache = CacheEntry.collection()

    def get(k):
        e = cache.get(k)
        if e is None:
            return -1
        cache.update(k)                        # delete+repush = move to most-recent
        return e.value

    def put(k, v):
        if k in cache:
            cache.update(k, value=v)
        else:
            cache.push(CacheEntry(key=k, value=v))

    put("1", 1); put("2", 2)
    print("get(1) ->", get("1"), "          (touches 1; 2 is now LRU)")
    put("3", 3)
    print("put(3)    evicts 2:  get(2) ->", get("2"))
    put("4", 4)
    print("put(4)    evicts 1:  get(1) ->", get("1"))
    print("get(3) ->", get("3"), " get(4) ->", get("4"))
    print("  -> correct LRU semantics; the custom part was ~25 lines of OrderedDict.")


# =============================================================================
# 2) MIN MAX STACK -- push/pop LIFO, but peek_min()/peek_max() in O(1).
#    A stock structure plus ONE extra behavior = the `provides` mechanism.
# =============================================================================

@register_backend("minmax_stack", costs={
    "insert": "O(1)", "peek_min": "O(1)", "peek_max": "O(1)",
}, note="LIFO stack with O(1) running min and max via aux arrays")
class MinMaxStack(Backend):
    caps = frozenset({"extract", "peek"})
    provides = {"peek_min": "O(1)", "peek_max": "O(1)"}   # custom ops

    def __init__(self):
        self.items, self.keys = [], []
        self.mins, self.maxs = [], []

    def insert(self, key, item):
        self.items.append(item); self.keys.append(key)
        self.mins.append(min(key, self.mins[-1]) if self.mins else key)
        self.maxs.append(max(key, self.maxs[-1]) if self.maxs else key)
        return len(self.items) - 1

    def pop_best(self):                        # LIFO top
        if not self.items:
            return None
        self.keys.pop(); self.mins.pop(); self.maxs.pop()
        return self.items.pop()

    def peek_best(self):
        return self.items[-1] if self.items else None

    def peek_min(self):
        return self.mins[-1] if self.mins else None

    def peek_max(self):
        return self.maxs[-1] if self.maxs else None

    def __len__(self):
        return len(self.items)


class Reading(FluxModel):
    v: int

    class flux:
        order_by = "v"
        structure = MinMaxStack                # <- custom backend, by CLASS


def demo_minmax_stack():
    rule("2) MIN MAX STACK  (custom ops flow straight through the collection)")
    s = Reading.collection()
    for v in [5, 1, 9, 3]:
        s.push(Reading(v=v))
    print("pushed 5,1,9,3 (LIFO)")
    print("peek (top)   :", s.peek())
    print("s.peek_min() :", s.peek_min(), "   <- custom op, delegated to the backend")
    print("s.peek_max() :", s.peek_max())
    s.pop(); s.pop()                            # pop 3, then 9
    print("after 2 pops -> top:", s.peek(), "| min:", s.peek_min(), "| max:", s.peek_max())


# =============================================================================
# 3) STOCK PRICE FLUCTUATION -- corrections + current min/max.
#    ZERO custom code: declare, update() for corrections, O(1) swap for max.
# =============================================================================

class Price(FluxModel):
    ts: int
    price: int

    class flux:
        order_by = "price"
        order = Order.MIN
        index = ("ts",)


def demo_stock():
    rule("3) STOCK PRICE FLUCTUATION  (no custom code -- declare + update + swap)")
    sp = Price.collection()
    for ts, price in [(1, 10), (2, 5), (3, 30)]:
        sp.push(Price(ts=ts, price=price))
    print("stream: (t1,10) (t2,5) (t3,30)")
    print("minimum():", sp.peek().price)
    print("maximum():", sp.swap(Order.MAX).peek().price, "  <- O(1) swap, not a rebuild")
    sp.swap(Order.MIN)

    sp.update(2, price=25)                      # correction: t2 was 25, not 5
    print("correction t2: 5 -> 25 via update(2, price=25)")
    print("minimum():", sp.peek().price, " maximum():", sp.swap(Order.MAX).peek().price)


# =============================================================================
# 4) NUMBER OF RECENT CALLS -- requests in the last 3000ms. Two lines.
# =============================================================================

def demo_recent_calls():
    rule("4) NUMBER OF RECENT CALLS  (SlidingWindow, basically a one-liner)")
    w = SlidingWindow(window=3000, limit=float("inf"))
    for t in [1, 100, 3001, 3002]:
        w.allow("ping", now=t)
        print(f"  ping({t}) -> {w.count('ping', t)} calls in window")


# =============================================================================
# 5) The payoff: custom structures join the COST ENGINE like built-ins.
# =============================================================================

def demo_recommend_with_custom():
    rule("5) recommend() now sees YOUR structures (lru, minmax_stack) too")
    print("cache-shaped workload (insert + lookup + delete):")
    recommend({"n": 10_000, "insert": 10_000, "lookup_key": 500_000, "delete_key": 5_000})
    print("\nstack-with-extremes workload (insert + peek_min + peek_max):")
    recommend({"n": 10_000, "insert": 100_000, "peek_min": 100_000, "peek_max": 100_000})


if __name__ == "__main__":
    demo_lru()
    demo_minmax_stack()
    demo_stock()
    demo_recent_calls()
    demo_recommend_with_custom()
    print("\nfluxds: you write the 25 lines that differ; the library provides the rest.\n")
