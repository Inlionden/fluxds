# Changelog

All notable changes to fluxds are documented here. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/); versions follow SemVer.

## [0.1.0] — 2026-07 (initial release)

### Added
- **`FluxModel`** — declarative base class (own metaclass, no Pydantic, zero
  dependencies). Declare fields plus a nested `flux:` policy block
  (`order_by`, `order`, `index`, `structure`, `bounded`).
- **`Collection`** — the live runtime structure: `push`, `pop`, `peek`,
  `swap(order)`, `swap_structure(name)`, `delete`, `update`, `[key]`, `in`,
  `by(field, value)`, `rank`, `top(k)`, `around`, `ordered`.
- **Backends** — `HeapBackend` (double-ended heap, O(1) min↔max swap),
  `SortedBackend` (indexable skip list with O(log n) rank/select).
- **Custom structures** — `Backend` base + `@register_backend(name, costs=...)`;
  custom ops (via `provides`) delegate straight through the collection.
- **`compose()`** — fuse a backend with `HashIndex`, `BloomFilter`,
  `ExpiryTTL`, `BoundedSize`; each operation routes to its owner layer.
- **Cost engine** — `swot(a, b)`, `recommend(workload)`, `register_profile()`,
  and a `CATALOG` of complexity profiles.
- **Rate limiting** — `SlidingWindow`, `TieredLimiter`.
- 27 unit tests; runnable examples under `examples/`.

### Known gaps (planned)
- `flux()` no-class front door; compose-as-keywords; `flux.cache()` preset.
- `search(strategy=...)` algorithm-skeleton engine (BFS/Dijkstra/A*).
- Declarative eviction policies (`evict="lru"/"lfu"`); DB source/sink adapters.
