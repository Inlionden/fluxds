"""
fluxds compose() demo -- a cache fused from FOUR independent layers, each
owning exactly one operation. Run:  python examples/compose_demo.py
"""

from fluxds import compose, HeapBackend, HashIndex, BloomFilter, ExpiryTTL, BoundedSize


class Entry:
    def __init__(self, key, value, ts):
        self.key, self.value, self.ts = key, value, ts
    def __repr__(self):
        return f"Entry({self.key!r}, {self.value!r}, ts={self.ts})"


def rule(t): print("\n" + "=" * 72 + f"\n{t}\n" + "=" * 72)


cache = compose(
    HeapBackend(order="min"),                          # owns: ordering (oldest-first)
    HashIndex("key"),                                  # owns: O(1) lookup by key
    BloomFilter(expected_items=1000, error_rate=0.01),  # owns: O(1) membership
    ExpiryTTL(ttl_seconds=8, time_field="ts"),          # owns: auto-expiry
    BoundedSize(3),                                     # owns: size cap
    key="ts",
)

rule("1) push 5 entries into a cap=3 cache -- overflow evicts the OLDEST")
for i, k in enumerate(["a", "b", "c", "d", "e"]):
    cache.push(Entry(k, value=i * 10, ts=i))
    print(f"  pushed {k} (ts={i}) -> size now {len(cache)}")
print("survivors:", [cache[k] for k in ["c", "d", "e"] if cache[k]])
print("evicted lookups (HashIndex correctly says gone):",
      "a ->", cache["a"], "| b ->", cache["b"])

rule("2) membership check routes to BloomFilter, O(1), even for evicted keys")
print("'e' in cache (present)      :", "e" in cache)
print("'zzz' in cache (never seen) :", "zzz" in cache)
print("'a' in cache (EVICTED key)  :", "a" in cache,
      "  <- bloom never forgets; this is the accepted tradeoff for O(1) membership")

rule("3) TTL lazily expires stale entries on peek/pop")
cache2 = compose(
    HeapBackend(order="min"), HashIndex("key"),
    ExpiryTTL(ttl_seconds=8, time_field="ts"),
    key="ts",
)
cache2.push(Entry("old", 1, ts=0))
cache2.push(Entry("new", 2, ts=4))
print("peek at t=4  :", cache2.peek(now=4), " (age 4, not yet stale)")
print("peek at t=10 :", cache2.peek(now=10), " ('old' aged 10>8, dropped; 'new' aged 6 survives)")
print("size after   :", len(cache2))

rule("4) the routing table, stated plainly")
print("  push()      touches every layer    -- bottleneck = slowest (the heap, O(log n))")
print("  pop/peek    owned by the heap       -- O(log n) / O(1)")
print("  cache[key]  owned by HashIndex      -- O(1)")
print("  key in c    owned by BloomFilter    -- O(1), probabilistic, no false negatives")
print("  overflow    owned by BoundedSize    -- evicts the stale end when TTL is present")
