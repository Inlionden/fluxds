"""fluxds v0.1 test suite (stdlib unittest, no external deps)."""

import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fluxds import (
    FluxModel, Order, IndexableSkipList, UnsupportedOperation,
    SlidingWindow, TieredLimiter, recommend, swot,
    compose, HeapBackend, HashIndex, BloomFilter, ExpiryTTL, BoundedSize,
    Backend, register_backend, register_profile, CATALOG,
)


# -- models used across tests --------------------------------------------------
class Task(FluxModel):
    id: int
    priority: int
    class flux:
        order_by = "priority"
        order = Order.MIN
        index = ("id",)


class Entry(FluxModel):
    player: str
    score: int
    class flux:
        order_by = "score"
        order = Order.MAX
        index = ("player",)
        structure = "sorted"


# =============================================================================
class TestSkipList(unittest.TestCase):
    def test_rank_select_consistency(self):
        sl = IndexableSkipList()
        keys = random.sample(range(10000), 500)
        for k in keys:
            sl.insert((k, 0), f"v{k}")
        self.assertEqual(sl.size, 500)
        ordered = sorted(keys)
        # iteration is sorted by full key
        self.assertEqual([key for key, _ in sl], [(k, 0) for k in ordered])
        # select(rank(key)) round-trips
        for idx, k in enumerate(ordered):
            self.assertEqual(sl.rank((k, 0)), idx)
            self.assertEqual(sl.select(idx).key, (k, 0))

    def test_delete(self):
        sl = IndexableSkipList()
        for k in range(100):
            sl.insert((k, 0), k)
        self.assertTrue(sl.delete((50, 0)))
        self.assertFalse(sl.delete((50, 0)))
        self.assertEqual(sl.size, 99)
        self.assertEqual(sl.rank((51, 0)), 50)          # everything after shifts down
        for k in list(range(0, 50)) + list(range(51, 100)):
            self.assertTrue(sl.delete((k, 0)))
        self.assertEqual(sl.size, 0)


# =============================================================================
class TestHeapCollection(unittest.TestCase):
    def test_min_order_and_index(self):
        q = Task.collection(source=[Task(id=i, priority=p)
                                    for i, p in [(1, 5), (2, 2), (3, 9), (4, 1)]])
        self.assertEqual(q.peek().priority, 1)
        self.assertEqual(q[3].priority, 9)
        self.assertIn(2, q)
        self.assertNotIn(99, q)
        self.assertEqual([t.priority for t in q], [1, 2, 5, 9])

    def test_o1_swap(self):
        q = Task.collection(source=[Task(id=i, priority=i) for i in range(20)])
        self.assertEqual(q.peek().priority, 0)
        q.swap(Order.MAX)
        self.assertEqual(q.peek().priority, 19)
        q.swap(Order.MIN)
        self.assertEqual(q.peek().priority, 0)

    def test_delete_and_update(self):
        q = Task.collection(source=[Task(id=i, priority=i) for i in range(5)])
        self.assertTrue(q.delete(0))
        self.assertFalse(q.delete(0))
        self.assertEqual(len(q), 4)
        self.assertEqual(q.peek().priority, 1)
        q.update(4, priority=-1)                        # becomes the new min
        self.assertEqual(q.peek().priority, -1)
        self.assertEqual(q[4].priority, -1)

    def test_bounded_keeps_best(self):
        class Cap(FluxModel):
            v: int
            class flux:
                order_by = "v"; order = Order.MIN; index = ("v",); bounded = 3
        c = Cap.collection(source=[Cap(v=v) for v in [5, 1, 9, 2, 7]])
        self.assertEqual(len(c), 3)
        self.assertEqual(sorted(t.v for t in c), [1, 2, 5])  # keeps the 3 smallest

    def test_rank_raises_on_heap(self):
        q = Task.collection(source=[Task(id=1, priority=1)])
        with self.assertRaises(UnsupportedOperation):
            q.rank(1)


# =============================================================================
class TestSortedCollection(unittest.TestCase):
    def setUp(self):
        self.board = Entry.collection(source=[
            Entry(player=p, score=s) for p, s in
            [("alice", 50), ("bob", 90), ("cara", 30), ("dan", 70), ("eve", 10)]
        ])

    def test_top_and_rank(self):
        self.assertEqual([(e.player, e.score) for e in self.board.top(3)],
                         [("bob", 90), ("dan", 70), ("alice", 50)])
        self.assertEqual(self.board.rank("bob"), 1)
        self.assertEqual(self.board.rank("alice"), 3)
        self.assertEqual(self.board.rank("eve"), 5)

    def test_around(self):
        around = self.board.around("alice", radius=1)
        self.assertEqual([(r, e.player) for r, e in around],
                         [(2, "dan"), (3, "alice"), (4, "cara")])

    def test_update_moves_rank(self):
        self.board.update("eve", score=100)            # eve jumps to the top
        self.assertEqual(self.board.rank("eve"), 1)
        self.assertEqual(self.board.peek().player, "eve")

    def test_ordered_nondestructive(self):
        names = [e.player for e in self.board.ordered()]
        self.assertEqual(names, ["bob", "dan", "alice", "cara", "eve"])
        self.assertEqual(len(self.board), 5)           # ordered() did not drain


# =============================================================================
class TestComplexity(unittest.TestCase):
    def test_recommend_dijkstra_picks_fib(self):
        ranked = recommend({"n": 10_000, "insert": 10_000, "extract_min": 10_000,
                            "decrease_key": 50_000, "peek_min": 10_000}, show=False)
        self.assertEqual(ranked[0][0], "fib_heap")

    def test_recommend_lookup_picks_hash(self):
        ranked = recommend({"n": 10_000, "insert": 10_000, "lookup_key": 1_000_000,
                            "delete_key": 5_000}, show=False)
        self.assertEqual(ranked[0][0], "hash_index")

    def test_swot_heap_to_hash_loses_ordering(self):
        r = swot("binary_heap", "hash_index", show=False)
        lost = " ".join(r["threats"])
        self.assertIn("extract_min", lost)


# =============================================================================
class TestRateLimit(unittest.TestCase):
    def test_sliding_window(self):
        w = SlidingWindow(window=10, limit=3)
        results = [w.allow("a", t) for t in (0, 1, 2, 3)]
        self.assertEqual(results, [True, True, True, False])  # 4th in window denied
        self.assertTrue(w.allow("a", 12))                     # old ones expired

    def test_tiered(self):
        hub = TieredLimiter({
            "user":  (SlidingWindow(60, 2), lambda r: r["user"]),
            "model": (SlidingWindow(60, 100), lambda r: r["model"]),
        })
        req = {"user": "alice", "model": "gpt-4"}
        self.assertTrue(hub.allow(req, 0))
        self.assertTrue(hub.allow(req, 1))
        self.assertFalse(hub.allow(req, 2))                   # user tier exhausted


class Item:
    def __init__(self, key, value, ts):
        self.key, self.value, self.ts = key, value, ts


class TestCompose(unittest.TestCase):
    def make_cache(self, ttl=5, cap=3):
        return compose(
            HeapBackend(order="min"),         # ordering: oldest (smallest ts) first
            HashIndex("key"),                 # owner: lookup
            BloomFilter(expected_items=100, error_rate=0.01),  # owner: membership
            ExpiryTTL(ttl_seconds=ttl, time_field="ts"),        # owner: expiry
            BoundedSize(cap),                 # owner: size cap
            key="ts",
        )

    def test_push_and_lookup_routes_to_hashindex(self):
        c = self.make_cache()
        c.push(Item("a", 1, ts=0))
        c.push(Item("b", 2, ts=1))
        self.assertEqual(c["a"].value, 1)
        self.assertEqual(c["b"].value, 2)

    def test_membership_routes_to_bloom_no_false_negatives(self):
        c = self.make_cache()
        for i in range(20):
            c.push(Item(f"k{i}", i, ts=i))
        for i in range(20):
            self.assertIn(f"k{i}", c)              # bloom: never a false NEGATIVE
        self.assertNotIn("definitely-absent-key-xyz", c)

    def test_bounded_evicts_oldest(self):
        c = self.make_cache(ttl=1000, cap=3)
        for i in range(5):
            c.push(Item(f"k{i}", i, ts=i))
        self.assertEqual(len(c), 3)
        self.assertIsNone(c["k0"])                 # evicted (oldest ts)
        self.assertIsNone(c["k1"])
        self.assertEqual(c["k4"].value, 4)         # newest survives

    def test_ttl_lazily_expires_on_peek(self):
        c = self.make_cache(ttl=8, cap=100)
        c.push(Item("old", 1, ts=0))
        c.push(Item("new", 2, ts=4))
        self.assertEqual(c.peek(now=4).key, "old")   # old (age 4) not expired yet
        self.assertEqual(c.peek(now=10).key, "new")  # old (age 10>8) expired+dropped; new (age 6) survives
        self.assertEqual(len(c), 1)

    def test_lookup_without_hashindex_raises(self):
        c = compose(HeapBackend(order="min"), key="ts")
        c.push(Item("a", 1, ts=0))
        with self.assertRaises(UnsupportedOperation):
            c["a"]


import itertools
from collections import OrderedDict


@register_backend("test_lru", costs={"insert": "O(1)", "lookup_key": "O(1)",
                                     "delete_key": "O(1)"})
class _LRU(Backend):
    caps = frozenset({"extract", "peek", "remove"})
    provides = {"recency_size": "O(1)"}

    def __init__(self):
        self.d = OrderedDict()
        self._uid = itertools.count()

    def insert(self, key, item):
        uid = next(self._uid); self.d[uid] = item; return uid

    def pop_best(self):
        return self.d.popitem(last=False)[1] if self.d else None

    def pop_worst(self):
        return self.pop_best()

    def peek_best(self):
        return next(iter(self.d.values())) if self.d else None

    def remove(self, handle):
        return self.d.pop(handle, None) is not None

    def recency_size(self):
        return len(self.d)

    def __len__(self):
        return len(self.d)


class _CE(FluxModel):
    key: str
    value: int
    class flux:
        index = ("key",)
        bounded = 2
        structure = "test_lru"        # custom backend, referenced by name


class TestCustomBackend(unittest.TestCase):
    def test_lru_classic_sequence(self):
        c = _CE.collection()
        def get(k):
            e = c.get(k)
            if e is None:
                return -1
            c.update(k)                # touch
            return e.value
        def put(k, v):
            c.update(k, value=v) if k in c else c.push(_CE(key=k, value=v))
        put("1", 1); put("2", 2)
        self.assertEqual(get("1"), 1)
        put("3", 3)                    # evicts 2 (LRU)
        self.assertEqual(get("2"), -1)
        put("4", 4)                    # evicts 1
        self.assertEqual(get("1"), -1)
        self.assertEqual(get("3"), 3)
        self.assertEqual(get("4"), 4)

    def test_custom_op_delegation(self):
        c = _CE.collection()
        c.push(_CE(key="a", value=1))
        self.assertEqual(c.recency_size(), 1)      # backend method via collection
        with self.assertRaises(AttributeError):
            c.definitely_not_an_op()

    def test_structure_by_class(self):
        class M(FluxModel):
            v: int
            class flux:
                order_by = "v"; structure = _LRU
        col = M.collection()
        col.push(M(v=1))
        self.assertEqual(len(col), 1)

    def test_registered_in_catalog_and_recommend(self):
        self.assertIn("test_lru", CATALOG)
        ranked = recommend({"n": 1000, "insert": 1000, "lookup_key": 100_000},
                           show=False)
        self.assertIn("test_lru", [name for name, _ in ranked])

    def test_register_profile_rejects_bad_costs(self):
        with self.assertRaises(ValueError):
            register_profile("bad", {"insert": "O(2^n)"})
        with self.assertRaises(ValueError):
            register_profile("bad", {"insert": "O(1) sometimes"})


class TestSwapStructure(unittest.TestCase):
    def test_heap_to_sorted_migration_keeps_data_and_gains_rank(self):
        q = Task.collection(source=[Task(id=i, priority=p)
                                    for i, p in [(1, 5), (2, 2), (3, 9)]])
        with self.assertRaises(UnsupportedOperation):
            q.rank(1)                              # heap can't rank
        q.swap_structure("sorted")                 # O(n log n) migration
        self.assertEqual(len(q), 3)
        self.assertEqual(q.rank(2), 1)             # now it can
        self.assertEqual([t.priority for t in q.ordered()], [2, 5, 9])
        self.assertEqual(q[3].priority, 9)         # index survived


if __name__ == "__main__":
    unittest.main(verbosity=2)
