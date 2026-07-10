"""
fluxds.compose -- fuse a primary ordering backend with independent layers, each
owning exactly one operation, picked because it has the best complexity for it.

    compose(primary_backend, *layers, key=...)

Layers:
    HashIndex(*fields)              owns:  ds[value] / lookup           O(1)
    BloomFilter(expected, error)    owns:  value in ds / membership     O(1) (probabilistic, no false negatives)
    ExpiryTTL(ttl, time_field)      owns:  auto-eviction of stale items O(1) lazy, on pop/peek
    BoundedSize(n)                  owns:  size cap, evicts the worst   O(log n) via primary.pop_worst

The primary backend (a HeapBackend or SortedBackend) always owns next()/pop()/
peek() -- ordering/extraction. push() touches every layer, so its cost is
bottlenecked by the slowest one -- an explicit, accepted tradeoff (see Doc 1's
"Complexity Routing Rule").

Known, accepted tradeoff: BloomFilter cannot un-learn a key. After an item is
evicted/expired, `in` may still report a (rare) false positive for its key --
that is the price of O(1) membership, not a bug.
"""

from __future__ import annotations
import math
import operator
import time

from .backends import UnsupportedOperation


# =============================================================================
# Layers -- each owns exactly one capability.
# =============================================================================

class HashIndex:
    """Owns O(1) lookup-by-field. Can index more than one field."""
    def __init__(self, *fields):
        self.fields = fields
        self.tables = {f: {} for f in fields}

    def add(self, item):
        for f in self.fields:
            self.tables[f][getattr(item, f)] = item

    def remove(self, item):
        for f in self.fields:
            self.tables[f].pop(getattr(item, f), None)

    def get(self, field, value, default=None):
        return self.tables[field].get(value, default)


class BloomFilter:
    """Owns O(1) probabilistic membership. No false negatives; rare false
    positives. Uses the Kirsch-Mitzenmacher trick: derive k hashes from 2."""
    def __init__(self, expected_items=1000, error_rate=0.01):
        self.size = max(8, int(-(expected_items * math.log(error_rate)) / (math.log(2) ** 2)))
        self.k = max(1, round((self.size / max(expected_items, 1)) * math.log(2)))
        self.bits = bytearray((self.size + 7) // 8)

    def _slots(self, key):
        h1 = hash(("flux-bloom-1", key)) % self.size
        h2 = hash(("flux-bloom-2", key)) % self.size
        for i in range(self.k):
            yield (h1 + i * h2) % self.size

    def add(self, key):
        for idx in self._slots(key):
            self.bits[idx // 8] |= (1 << (idx % 8))

    def __contains__(self, key):
        return all(self.bits[idx // 8] & (1 << (idx % 8)) for idx in self._slots(key))


class ExpiryTTL:
    """Owns auto-eviction: an item is stale once now - item.<time_field> > ttl."""
    def __init__(self, ttl_seconds, time_field):
        self.ttl = ttl_seconds
        self.time_field = time_field

    def is_expired(self, item, now=None):
        now = time.time() if now is None else now
        return (now - getattr(item, self.time_field)) > self.ttl


class BoundedSize:
    """Owns the size cap; ComposedCollection evicts the primary's worst item."""
    def __init__(self, n):
        self.n = n


# =============================================================================
# compose() -- fuse a primary backend with whichever layers were passed in.
# =============================================================================

def compose(primary, *layers, key=None):
    return ComposedCollection(primary, layers, key)


class ComposedCollection:
    def __init__(self, primary, layers, key):
        self.primary = primary
        self.keyfn = (operator.attrgetter(key) if isinstance(key, str)
                      else key) if key else (lambda x: x)

        self.hash_index = _first(layers, HashIndex)
        self.bloom      = _first(layers, BloomFilter)
        self.ttl        = _first(layers, ExpiryTTL)
        self.bound      = _first(layers, BoundedSize)
        self._primary_field = self.hash_index.fields[0] if self.hash_index else None

    # -- writes: touch every layer (bottleneck = slowest layer) --------------
    def push(self, item):
        self.primary.insert(self.keyfn(item), item)        # ordering layer
        if self.hash_index:
            self.hash_index.add(item)                       # lookup layer
        if self.bloom and self._primary_field:
            self.bloom.add(getattr(item, self._primary_field))  # membership layer
        if self.bound is not None and len(self.primary) > self.bound.n:
            # With a TTL layer, "ordering" already means oldest-first, so
            # overflow should evict from the SAME (stale) end TTL drains from.
            # Without TTL, ordering means ranking, so overflow evicts the
            # opposite (worst-ranked) end -- the leaderboard "keep best N" policy.
            stale = self.primary.pop_best() if self.ttl else self.primary.pop_worst()
            self._forget(stale)
        return item

    def extend(self, items):
        for it in items:
            self.push(it)
        return self

    def _forget(self, item):
        if item is not None and self.hash_index:
            self.hash_index.remove(item)

    def _expire_stale(self, now=None):
        if not self.ttl:
            return
        while len(self.primary) and self.ttl.is_expired(self.primary.peek_best(), now):
            self._forget(self.primary.pop_best())

    # -- reads/extraction: routed to whichever layer owns the operation ------
    def peek(self, now=None):
        self._expire_stale(now)
        return self.primary.peek_best()

    def pop(self, now=None):
        self._expire_stale(now)
        item = self.primary.pop_best()
        self._forget(item)
        return item

    def __getitem__(self, value):           # owner: HashIndex
        self._require(self.hash_index, "[] lookup", "HashIndex(...)")
        return self.hash_index.get(self._primary_field, value)

    def __contains__(self, value):           # owner: BloomFilter if present, else HashIndex
        if self.bloom:
            return value in self.bloom
        if self.hash_index:
            return value in self.hash_index.tables[self._primary_field]
        self._require(None, "membership", "BloomFilter(...) or HashIndex(...)")

    def __len__(self):
        return len(self.primary)

    def __iter__(self):
        return self

    def __next__(self):
        item = self.pop()
        if item is None:
            raise StopIteration
        return item

    def _require(self, layer, opname, needed):
        if layer is None:
            raise UnsupportedOperation(f"{opname} needs a {needed} layer composed in")


def _first(layers, cls):
    return next((l for l in layers if isinstance(l, cls)), None)
