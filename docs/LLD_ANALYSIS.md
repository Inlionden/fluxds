# fluxds vs. the LLD Problem Universe

Analysis of a curated list of ~300 real LLD interview/design problems (the
"LRU Cache ... Word Guessing Game" list), bucketed by what data-structure work
they actually demand — and what that implies for what fluxds should ship.

**The conclusion up front:** the list does NOT call for 20 prebuilt components.
It calls for ONE customizable core. The same ~6 needs repeat across hundreds of
problems with small variations (what to order by, what to evict, what extra op
to expose, what window to aggregate). Variations are cheap for a *user* to
declare or subclass, and expensive for a *library* to enumerate. So fluxds
ships mechanisms, not a zoo:

    declare the policy        (order_by / index / bounded / structure)
    subclass the backend      (your mechanics, ~25 lines)
    register it               (one decorator: named, swappable, cost-analyzed)
    everything else is free   (index, eviction, compose, swap, recommend)

---

## The buckets

| # | Bucket | ~count | Representatives from the list | How fluxds plays |
|---|--------|-------|-------------------------------|------------------|
| A | **Caches & eviction** | ~15 | LRU Cache, LRU with Serialization, Specialized Cache, Ranked Cache, On-Device AI Feature Cache, Caching Library with Pluggable Eviction Policies, Key-Value Store with TTL, Snapchat Ephemeral Messaging | **Custom backend** (a recency/frequency backend is ~25 lines) + `bounded=` + `ExpiryTTL`. The "pluggable eviction policy" problem *is literally* the fluxds backend contract. |
| B | **Priority / ordered working sets** | ~25 | Design A Leaderboard, Real-Time Top-K Players, Customer Support Leaderboard, Order Book Matching, Prioritized Job Queue with Retries, Physician Consultation Queue, Delayed Payment System, Payment Scheduler, Elevator Dispatcher, Smallest Number in Infinite Set, Stock Price Fluctuation | **Native declare** — `order_by` + `index` + `structure="heap"/"sorted"`; `update()` for reprioritize/corrections; `rank/top/around` for leaderboards; O(1) `swap()` for min/max both needed. |
| C | **Time windows / streaming stats** | ~20 | Design Hit Counter, Number of Recent Calls, Moving Average from Data Stream, Tweet Counts Per Frequency, Transaction Statistics, Fraud Detection Rolling Windows, Active Users in N Minutes, High Frequency Sensor Aggregator, KV Store with Sliding Window QPS | **Native** (`SlidingWindow`) + custom aggregator backends for sum/avg windows. |
| D | **Frequency / uniqueness tracking** | ~10 | Frequency Tracker, Top K Frequent Elements Stream, First Unique Number, All O'one Data Structure, Maximum Frequency Stack, Anagram Store, Logger Rate Limiter | **Custom backend** — a frequency-bucket backend; registered once, reused across all of these. |
| E | **Augmented stacks / queues / buffers** | ~18 | Max Stack, Min Max Stack, Stack with Increment, Circular Buffer/Queue/Deque, Ring Buffer, Dinner Plate Stacks, Browser History, Undo/Redo (x2), Text Editor | **Custom backend + `provides`** — the whole point of these problems is one extra op on a standard structure (`peek_max` on a stack). That's the `provides` mechanism. |
| F | **Rate limiting / admission control** | ~8 | API Rate Limiter, Rate Limiter for an AI Hub, Token Bucket, Throttle, Circuit Breaker, Async Limit, Batching with Timeout | **Native** (`SlidingWindow`, `TieredLimiter`); token-bucket = tiny custom class. |
| G | **KV stores / ledgers / CRUD** | ~45 | In-Memory Database, Banking systems (x8), Transaction ledgers (x10), Multi-Currency Wallet, Splitwise, Time Based Key-Value Store | **Partial** — the core is a dict + invariants (not fluxds); fluxds enters exactly where ordering does: top-merchant, recent-N history, per-key version lists (custom backend). |
| H | **Domain OOP / state machines / games** | ~110 | Parking Lot, Vending Machine, ATM, Elevator System, Chess, Tetris, 2048, Snake & Ladder, Flight Booking, Library Management, Meeting Rooms | **Component-inside** — fluxds is not the design, it's the working-set *inside* it: free-slot min-heap in Parking Lot, per-direction stop heaps in Elevator, seat-hold TTL cache in Ticketmaster, waitlist priority queue in Booking. |
| I | **"Build the structure itself"** | ~20 | Design HashMap, Design Skip List, Design Linked List, Self-Balancing BST, Min Heap, Custom Dynamic Array, Circular Deque | **The customization showcase** — build it once as a `Backend` subclass and it instantly gains index/bounded/compose/swap/recommend. The interview answer becomes reusable infrastructure. |

**Bottom line:** ~96 problems (A–F) are directly fluxds-shaped; ~45 (G) partially;
~110 (H) use fluxds as an internal component; ~20 (I) are the customization story
itself. Only a residue (pure math/geometry/concurrency-primitive problems) is out
of scope entirely.

## Why "customizable" beats "20 components"

Across buckets A, D, E, I the *mechanics* differ per problem (recency dict,
frequency buckets, aux-min stack, version list...) but the *surroundings* are
identical every single time: keyed lookup, size cap, eviction, iteration,
composition, cost reasoning. Hand-rolling the surroundings is where interview
and production time actually goes. So:

- **fluxds ships the surroundings once** (Collection, compose, policy, cost engine).
- **You ship the 25 lines that are actually different** (the backend).
- **Registration** makes your 25 lines a first-class citizen: nameable in a
  `flux:` policy, targetable by `swap_structure()`, visible to `recommend()`.

## HLD footnote

In HLD interviews fluxds is the *per-node in-process tier* answer: what lives in
each service instance's memory — the hot cache, the rate-limiter window, the
top-K aggregation — before you reach for Redis. Same declarations, smaller n.

## Recipes (problem -> fluxds expression)

| Problem (from the list) | Recipe |
|---|---|
| LRU Cache | custom `LRUBackend` (OrderedDict, ~25 lines) + `bounded=cap`, `index=("key",)`; `update(k)` = touch |
| Min Max Stack | custom stack backend + `provides={"peek_min","peek_max"}` |
| Stock Price Fluctuation | `order_by="price"` heap + `index=("ts",)`; corrections = `update()`; min/max = O(1) `swap()` |
| Design Hit Counter / Recent Calls | `SlidingWindow(300, inf)` -> `count()` |
| Real-Time Top-K Leaderboard | `structure="sorted"` + `rank/top/around` |
| Prioritized Job Queue with Retries | heap + `update(id, priority=...)` on retry |
| Delayed Payment / Payment Scheduler | `order_by="due_ts"` + drain-while-due loop |
| First Unique Number | custom insertion-order-unique backend |
| Ticketmaster seat holds | `compose(heap, HashIndex, ExpiryTTL, BoundedSize)` |
| Parking Lot (inside) | free slots = `order_by=slot_id` min collection per size |
