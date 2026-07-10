# fluxds v1 — Usage First

This file is written BEFORE the library is finished, on purpose. Every script
below is the code a normal Python developer *should* be able to type. Where the
current library already runs it, it says RUNS TODAY. Where it doesn't, that gap
IS the build list. The library must bend to these scripts, never the reverse.

The one-line promise:

> **You fetched some data. fluxds keeps it ordered, findable, deduped, capped,
> and fresh — with one line — and lets you change your mind later without
> rewriting anything.**

The four pillars, said in user language (not builder language):

| Pillar | Builder words (old) | User words (what it's FOR) |
|---|---|---|
| Swap | "O(1) strategy swap, backend migration" | **Change your mind cheaply.** Requirements changed? Flip one argument, keep all your code. |
| Compose | "layers own operations, routing rule" | **Features are keywords, not classes.** `index=`, `unique=`, `ttl=`, `limit=` — stack what you need. |
| Pipeline | "chainable DSL of stages" | **Declare once, feed forever.** Set the rules at creation; every `push()` obeys them automatically. |
| Skeletons | "frontier expansion pattern" | **The algorithm is a parameter.** `search(..., strategy="bfs")` -> change one word -> Dijkstra. |

---

## Script 1 — The 60-second first touch (this decides adoption)

You fetched 300 rows from an API/DB. You want them useful *now*. No classes,
no inheritance, no ceremony — dicts straight from `json()` must work:

```python
from fluxds import flux

rows = requests.get("https://api.shop.com/orders?status=open").json()

orders = flux(rows, by="eta", index="id")     # ordered + findable. One line.

orders.pop()          # -> the order due soonest
orders.peek()         # -> look without removing
orders["ORD-982"]     # -> O(1) lookup by id (no scanning)
orders.top(5)         # -> five most urgent, non-destructive
"ORD-1" in orders     # -> True/False instantly
len(orders)
```

Why this matters: today fluxds forces `class X(FluxModel)` even to sort three
things. The `flux()` function is the missing front door. (`FluxModel` stays —
it's the typed path for real apps, Script 7.)

- `by=` accepts a field name (works for dicts AND objects) or any callable.
- STATUS: **GAP — build `flux()` factory + dict/attr key access.**

## Script 2 — Change your mind cheaply (Swap, the pillar in one verb)

Week 1 the product wants FIFO. Week 3, priority. Week 6, "also show me the
lowest". Week 8, ranks. Nobody rewrites anything:

```python
jobs = flux(by="created_at")                  # week 1: oldest first

jobs.swap(order="max")                        # week 3 morning: newest first, O(1)
jobs.swap(by="priority", order="max")         # week 3 launch: re-key, O(n), reported
jobs.swap(structure="sorted")                 # week 8: unlocks rank/top/around, O(n log n)

jobs.rank(job_id)                             # works now, same object, same call sites
```

One verb, three depths — and before any non-free swap, fluxds tells you the
price (that's the SWOT/cost engine doing its real job):

```python
jobs.swap(structure="sorted", explain=True)
#  cost: O(n log n) migration, n=4,812  (~8ms est.)
#  gains: rank(), top(k), around(), ordered()
#  loses: nothing you currently call
```

- STATUS: `swap(order=)` RUNS TODAY (as `.swap(Order.MAX)`); `swap_structure()`
  RUNS TODAY. **GAP — unify under one `swap()` verb, add `by=` re-key, add
  `explain=True` (wire the existing swot engine to the call site).**

## Script 3 — The leaderboard (the canonical demo)

```python
board = flux(by="score", order="max", index="player",
             structure="sorted", limit=100)          # top-100 only, auto-evict

board.push({"player": "alice", "score": 1200})
board.update("alice", score=1450)                     # re-ranks automatically

board.top(10)                                         # the podium
board.rank("alice")                                   # -> 3
board.around("alice", 2)                              # neighbours: who's ahead/behind
```

- STATUS: RUNS TODAY via FluxModel (rank/top/around/update/bounded all tested).
  **GAP — only the `flux()` front door.**

## Script 4 — A cache is one line (Compose = keywords, not classes)

The LLD-list analysis showed caches are the #1 recurring problem. So a cache
must not require importing four layer classes or writing a backend:

```python
cache = flux.cache(limit=1000, ttl=300, evict="lru")

cache["user:42"] = profile          # dict feel
cache["user:42"]                    # hit -> refreshes recency
cache.get("user:99", None)          # miss -> None, no KeyError
```

And the general form — compose as plain keywords on any collection:

```python
feed = flux(by=hotness, order="max",
            unique="url",           # dedupe on push (hash or bloom underneath)
            limit=50,               # keep best 50
            ttl=3600)               # drop stale posts
```

- STATUS: every piece EXISTS (compose.py has HashIndex/BloomFilter/ExpiryTTL/
  BoundedSize; LRU backend proven in examples). **GAP — lift them from
  `compose(HeapBackend(), HashIndex(...), ...)` into `flux()` kwargs +
  `flux.cache()` preset + ship `evict="lru"` declaratively.**

## Script 5 — Declare once, feed forever (Pipeline, the useful version)

The doc-1 pipeline was `.dedupe().score().into().expire().emit()` — a chain you
*read*. Usage-first says: users don't want to read a chain, they want to set
rules once and then just `push()`. The pipeline IS the constructor config:

```python
feed = flux(by=lambda p: p["likes"] / (1 + hours_old(p)),   # score
            order="max",                                     # rank
            unique="url",                                    # dedupe
            ttl=6*3600,                                      # expire
            limit=50)                                        # window

for post in kafka_stream:        # forever:
    feed.push(post)              # dedupe+score+rank+expire+cap, automatic

feed.top(10)                     # the front page, any time
```

- STATUS: same gaps as Script 4. The separate chained-DSL from doc 1 is hereby
  **demoted** — config-at-construction is the pipeline. (Erase candidate.)

## Script 6 — The algorithm is a parameter (Skeletons, the useful version)

Nobody wants a `Skeleton` class with five hook kwargs. They want to search a
graph and change strategy by changing a word:

```python
from fluxds import search

path = search(start="A", goal="H", expand=graph.neighbors)                 # BFS
path = search(start="A", goal="H", expand=graph.neighbors,
              strategy="dijkstra", cost=lambda a, b: w[a, b])              # weights
path = search(start="A", goal="H", expand=graph.neighbors,
              strategy="astar", cost=..., heuristic=straight_line)         # A*
path = search(start="A", goal=None, expand=fs.children, strategy="dfs")    # walk
```

Under the hood `strategy=` swaps the frontier structure — the pillar, verbatim
— but the user just sees one function that grows with them.

- STATUS: **GAP — not built at all. Small: one loop + frontier choice (~80
  lines), highest wow-per-line in the whole project.**

## Script 7 — The typed path (FluxModel, for real apps)

When the working set is a real domain object, declare it once — same features,
IDE autocomplete, one source of truth:

```python
from fluxds import FluxModel

class Job(FluxModel):
    id: int
    priority: int
    deadline: float
    class flux:
        order_by = "priority"
        order    = "max"
        index    = ("id",)
        limit    = 10_000

q = Job.collection()
q.push(Job(id=1, priority=5, deadline=t))
```

- STATUS: RUNS TODAY (rename `bounded` -> `limit` for consistency).

## Script 8 — Your own structure, adopted as family (the differentiator)

When nothing fits, write ~25 lines of mechanics; fluxds supplies everything
around them — and even ranks your structure against the built-ins:

```python
from fluxds import Backend, register_backend, flux, recommend

@register_backend("freq", costs={"insert": "O(1)", "peek_min": "O(1)"})
class FrequencyBuckets(Backend):
    """First-Unique / Top-K-Frequent style structure."""
    provides = {"most_common": "O(1)", "least_common": "O(1)"}
    ...  # insert / pop_best / peek_best / __len__

tracker = flux(structure="freq", index="word")
tracker.most_common()        # custom op, callable directly

recommend({"n": 10_000, "insert": 10_000, "peek_min": 500_000})
# -> your "freq" ranked right next to heap/skiplist
```

- STATUS: RUNS TODAY via FluxModel (tested); **GAP — only the `flux()` door.**

---

# The build list this extracts (dream minus reality)

| # | Gap | Size | Notes |
|---|---|---|---|
| 1 | `flux()` factory: no-class entry, dicts AND objects (`by`/`index` do key-or-attr) | M | the single biggest usability unlock |
| 2 | One `swap()` verb: `order=` (O(1)) / `by=` (O(n) re-key, new) / `structure=` (merge swap_structure) + `explain=True` via the existing swot engine | M | the pillar, finally in one place |
| 3 | Compose as kwargs: `unique=`, `ttl=`, `limit=` on `flux()`; keep `compose()` as the internal mechanism | M | kills the class-imports ceremony |
| 4 | `flux.cache(limit, ttl, evict="lru")` preset + ship the LRU backend in-lib (it's already written in examples) | S | #1 LLD problem becomes 1 line |
| 5 | `search(start, goal, expand, strategy=, cost=, heuristic=)` | S | pillar 4, ~80 lines, biggest wow |
| 6 | Renames for one vocabulary: `bounded`->`limit`, `Order.MIN`->`"min"` accepted everywhere | S | consistency = learnability |
| 7 | ERASE/demote: chained pipeline DSL idea (replaced by Script 5 config), `prototype/` folder (superseded by the package + this doc) | S | less surface, clearer story |

Rule going forward: **these scripts are the spec.** A feature is "done" when its
script above runs unmodified, and no feature gets built that has no script here.
