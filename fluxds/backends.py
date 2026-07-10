"""
fluxds.backends -- L0, the pure mechanics. Each backend stores (orderkey, item)
entries and exposes a small, uniform contract. Backends know nothing about
FluxModel; they work on opaque comparable keys + opaque items.

Contract (a backend declares which `caps` it actually supports):
    insert(key, item) -> handle      add an entry, return an opaque handle
    pop_best()        -> item|None   remove the extremal item (current order)
    pop_worst()       -> item|None   remove the anti-extremal item (for bounded=)
    peek_best()       -> item|None   inspect the extremal item
    remove(handle)    -> bool        delete a specific entry by handle
    position(handle)  -> int         1-based rank from the best end      [cap: rank]
    select(pos)       -> item        item at 1-based rank from best end   [cap: select]
    iter_ordered()    -> iterator    best -> worst                        [cap: ordered]
    set_order(order)  -> None        flip min<->max in O(1)               [cap: swap]
    __len__()
"""

from __future__ import annotations
import heapq
import itertools
import random


class UnsupportedOperation(Exception):
    """Raised when a backend is asked for an op outside its capability set."""


class Backend:
    """Subclass this to define YOUR OWN structure. Implement the core contract
    (insert/pop_best/peek_best/__len__ at minimum, plus whatever caps you claim)
    and any extra public methods become custom ops, reachable straight through a
    Collection (declare them in `provides` with their costs, for documentation
    and for the cost engine). Register with @register_backend("name", costs=...)
    to make it nameable in flux policies, targetable by swap_structure(), and
    visible to recommend()/swot().
    """
    name = "backend"
    caps = frozenset()
    provides = {}          # custom op name -> cost string, e.g. {"peek_max": "O(1)"}

    def insert(self, key, item):        raise NotImplementedError
    def pop_best(self):                  raise NotImplementedError
    def pop_worst(self):                 raise NotImplementedError
    def peek_best(self):                 raise NotImplementedError
    def remove(self, handle):            self._unsupported("remove")
    def position(self, handle):          self._unsupported("position/rank")
    def select(self, pos):              self._unsupported("select/top")
    def iter_ordered(self):              self._unsupported("ordered iteration")
    def set_order(self, order):          self._unsupported("swap")
    def __len__(self):                   raise NotImplementedError

    def _unsupported(self, op):
        raise UnsupportedOperation(
            f"backend '{self.name}' does not support {op} "
            f"(caps: {sorted(self.caps)})"
        )


# =============================================================================
# HeapBackend -- a double-ended heap (DEPQ). Both ends always maintained, so
# flipping the extraction order is O(1). Deletion is lazy (O(log n) amortised).
# Strong at: insert/extract/peek/swap. Cannot: rank, select, ordered listing.
# =============================================================================

class _Rev:
    """Reverses ordering so heapq (min-only) can also serve as a max-heap."""
    __slots__ = ("k",)
    def __init__(self, k): self.k = k
    def __lt__(self, o): return o.k < self.k
    def __eq__(self, o): return self.k == o.k


class HeapBackend(Backend):
    name = "heap"
    caps = frozenset({"extract", "peek", "remove", "swap"})

    def __init__(self, order="min"):
        self.order = order
        self._min = []                 # (key, uid)
        self._max = []                 # (_Rev(key), uid)
        self._alive = {}               # uid -> item
        self._uid = itertools.count()

    def insert(self, key, item):
        uid = next(self._uid)
        self._alive[uid] = item
        heapq.heappush(self._min, (key, uid))
        heapq.heappush(self._max, (_Rev(key), uid))
        return uid

    def _clean(self, h):
        while h and h[0][1] not in self._alive:
            heapq.heappop(h)

    def _active(self):
        return self._min if self.order == "min" else self._max

    def _inactive(self):
        return self._max if self.order == "min" else self._min

    def pop_best(self):
        h = self._active(); self._clean(h)
        if not h:
            return None
        _, uid = heapq.heappop(h)
        return self._alive.pop(uid)

    def pop_worst(self):
        h = self._inactive(); self._clean(h)
        if not h:
            return None
        _, uid = heapq.heappop(h)
        return self._alive.pop(uid, None)

    def peek_best(self):
        h = self._active(); self._clean(h)
        return self._alive[h[0][1]] if h else None

    def remove(self, handle):          # lazy delete by uid
        return self._alive.pop(handle, None) is not None

    def set_order(self, order):
        self.order = order             # O(1) -- the whole swap

    def __len__(self):
        return len(self._alive)


# =============================================================================
# IndexableSkipList -- an order-statistic structure: O(log n) expected for
# insert / delete / rank / select. Each forward pointer carries a `width` =
# number of bottom-level nodes it spans, which is what makes rank/select work.
# =============================================================================

class _Node:
    __slots__ = ("key", "item", "forward", "width")
    def __init__(self, key, item, level):
        self.key = key
        self.item = item
        self.forward = [None] * level
        self.width = [0] * level


class IndexableSkipList:
    MAX_LEVEL = 32
    P = 0.5

    def __init__(self):
        self.head = _Node(None, None, self.MAX_LEVEL)
        self.level = 1
        self.size = 0

    def _rand_level(self):
        lvl = 1
        while random.random() < self.P and lvl < self.MAX_LEVEL:
            lvl += 1
        return lvl

    def insert(self, key, item):
        update = [self.head] * self.MAX_LEVEL
        rank = [0] * self.MAX_LEVEL
        x = self.head
        for i in reversed(range(self.level)):
            rank[i] = 0 if i == self.level - 1 else rank[i + 1]
            while x.forward[i] and x.forward[i].key < key:
                rank[i] += x.width[i]
                x = x.forward[i]
            update[i] = x

        lvl = self._rand_level()
        if lvl > self.level:
            for i in range(self.level, lvl):
                rank[i] = 0
                update[i] = self.head
                self.head.width[i] = self.size
            self.level = lvl

        node = _Node(key, item, lvl)
        for i in range(lvl):
            node.forward[i] = update[i].forward[i]
            update[i].forward[i] = node
            node.width[i] = update[i].width[i] - (rank[0] - rank[i])
            update[i].width[i] = (rank[0] - rank[i]) + 1
        for i in range(lvl, self.level):
            update[i].width[i] += 1

        self.size += 1
        return node

    def delete(self, key):
        update = [self.head] * self.MAX_LEVEL
        x = self.head
        for i in reversed(range(self.level)):
            while x.forward[i] and x.forward[i].key < key:
                x = x.forward[i]
            update[i] = x
        x = x.forward[0]
        if x is None or x.key != key:
            return False
        for i in range(self.level):
            if update[i].forward[i] is x:
                update[i].width[i] += x.width[i] - 1
                update[i].forward[i] = x.forward[i]
            else:
                update[i].width[i] -= 1
        while self.level > 1 and self.head.forward[self.level - 1] is None:
            self.level -= 1
        self.size -= 1
        return True

    def rank(self, key):
        """0-based count of nodes with node.key < key."""
        x = self.head
        r = 0
        for i in reversed(range(self.level)):
            while x.forward[i] and x.forward[i].key < key:
                r += x.width[i]
                x = x.forward[i]
        return r

    def select(self, index):
        """Node at 0-based ascending position `index`."""
        if not (0 <= index < self.size):
            raise IndexError(index)
        target = index + 1
        x = self.head
        traversed = 0
        for i in reversed(range(self.level)):
            while x.forward[i] and traversed + x.width[i] <= target:
                traversed += x.width[i]
                x = x.forward[i]
        return x

    def first(self):
        return self.head.forward[0]

    def __iter__(self):
        x = self.head.forward[0]
        while x:
            yield x.key, x.item
            x = x.forward[0]


# =============================================================================
# SortedBackend -- order-statistic collection built on the skip list. Adds
# rank / select / ordered listing on top of extract/peek/remove. O(1) swap too.
# =============================================================================

class SortedBackend(Backend):
    name = "sorted"
    caps = frozenset({"extract", "peek", "remove", "swap", "rank", "select", "ordered"})

    def __init__(self, order="min"):
        self.order = order
        self.sl = IndexableSkipList()
        self._uid = itertools.count()

    def insert(self, key, item):
        handle = (key, next(self._uid))     # (orderkey, uid) -- unique, comparable
        self.sl.insert(handle, item)
        return handle

    def _best_index(self):
        return 0 if self.order == "min" else self.sl.size - 1

    def _worst_index(self):
        return self.sl.size - 1 if self.order == "min" else 0

    def pop_best(self):
        if self.sl.size == 0:
            return None
        node = self.sl.select(self._best_index())
        self.sl.delete(node.key)
        return node.item

    def pop_worst(self):
        if self.sl.size == 0:
            return None
        node = self.sl.select(self._worst_index())
        self.sl.delete(node.key)
        return node.item

    def peek_best(self):
        if self.sl.size == 0:
            return None
        return self.sl.select(self._best_index()).item

    def remove(self, handle):
        return self.sl.delete(handle)

    def position(self, handle):             # 1-based from the best end
        asc = self.sl.rank(handle)
        return asc + 1 if self.order == "min" else self.sl.size - asc

    def select(self, pos):                  # pos: 1-based from the best end
        if not (1 <= pos <= self.sl.size):
            raise IndexError(pos)
        idx = pos - 1 if self.order == "min" else self.sl.size - pos
        return self.sl.select(idx).item

    def iter_ordered(self):
        items = [item for _, item in self.sl]
        if self.order == "max":
            items.reverse()
        return iter(items)

    def set_order(self, order):
        self.order = order                  # O(1) -- skip list is bidirectional

    def __len__(self):
        return self.sl.size


BACKENDS = {"heap": HeapBackend, "sorted": SortedBackend}


def register_backend(name, cls=None, *, costs=None, space="O(n)", note=""):
    """Register a custom Backend under a name (decorator or direct call).

        @register_backend("lru", costs={"insert": "O(1)", "lookup_key": "O(1)"})
        class LRUBackend(Backend): ...

    After registration the backend is: nameable in a flux policy
    (`structure = "lru"`), a valid target for swap_structure("lru"), and --
    if `costs` are declared -- part of the complexity CATALOG, so
    recommend()/swot() reason about it alongside the built-ins. Costs are
    strings like "O(1)", "O(log n) amortized", "O(n) expected". They are YOUR
    claims; the engine trusts them (benchmark to verify). Re-registering a
    name replaces it.
    """
    def _register(c):
        BACKENDS[name] = c
        c.name = name
        if costs is not None:
            from .complexity import register_profile
            register_profile(name, costs, space=space, note=note)
        return c
    return _register if cls is None else _register(cls)


def make_backend(spec, order="min"):
    """Build a backend from a registered name or a Backend subclass."""
    if isinstance(spec, str):
        try:
            cls = BACKENDS[spec]
        except KeyError:
            raise ValueError(f"unknown structure {spec!r}; choose from {sorted(BACKENDS)}")
    elif isinstance(spec, type) and issubclass(spec, Backend):
        cls = spec
    else:
        raise TypeError(f"structure must be a registered name or Backend subclass, got {spec!r}")
    try:
        return cls(order=order)
    except TypeError:            # custom backends where order is meaningless
        return cls()
