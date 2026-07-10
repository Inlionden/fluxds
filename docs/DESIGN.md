# fluxds — Design Doc 2: Usage, Layering & the FluxModel

> Companion to `fluxds_design_doc_1.docx`. Doc 1 described *what structures exist*.
> This doc answers a different, more important question: **how does a user actually use this, and what is the one primitive everything hangs off?**

---

## 0. The pivot from Doc 1

Doc 1 framed fluxds as ~25 named structures (MinHeap, MaxHeap, FenwickPQ…) sharing 5 ops.
That is the **engine**, not the **surface**. The lesson from studying real libraries (below) is:

- The ~25 structures become **backends** (internal mechanics, Layer 0).
- The thing the user *touches* is a **declarative model they inherit** — `FluxModel` —
  the same way you touch Pydantic's `BaseModel`, not its validators.
- `MinHeap`, `MaxHeap`, etc. survive only as **convenience presets** over backends.

**One sentence (revised):**
> *"Declare your runtime collection like a Pydantic model; fluxds gives it ordering, indexing, eviction, swap and composition for free — and lets you swap the backend without touching your code."*

fluxds is **not** a database and **not** a big-data tool. It is the **working-set layer**:
you pulled N items into RAM (hundreds → low millions), and now you *operate* on them.

---

## 1. What 5–6 real libraries actually wrap (and the shared lesson)

| Library | Its ONE primitive | What it wraps | The trick worth stealing |
|---|---|---|---|
| **Pydantic** | `BaseModel` | Python type annotations + validation | A **metaclass** reads annotations at *class-definition* time, builds a schema once; runtime is cheap. You declare *what*, it wires *how*. |
| **SQLModel** | one class that is *both* a Pydantic model **and** a SQLAlchemy table | Pydantic + SQLAlchemy | `table=True` flips a pure-data model into a persisted one. **Same class, two roles.** This is exactly "inherit my model" + "integrable with DB". |
| **LangGraph** | the **node** over a shared `State` | functions → nodes, control flow → edges | Everything is a node in a graph; swap behavior by editing the graph, not the functions. Adds checkpointing/persistence on top of a tiny primitive. |
| **LiteLLM** | one `completion()` call | 100+ providers (OpenAI/Groq/Anthropic…) | **Normalize many backends to one interface**; translate to each native format, map all errors to one type. Pure swap layer. |
| **FastAPI** | the **route** (`@app.get`) | a function + its signature | The decorator **analyzes the signature once at registration** to build a dependency tree; requests are cheap. Decorators *register*, they don't re-wrap per call. |
| **attrs / dataclasses** | the declared class | class annotations → `__init__`/`__eq__` | PEP 681 `dataclass_transform` lets a custom decorator/metaclass stay **type-checker-friendly** (IDE autocomplete on `Task(id=1, …)`). |

**The shared pattern (this is the whole game):**
1. Pick **one primitive**. (Model / Node / Route / Call)
2. Give a **declarative surface** — the user declares intent as a class/decorator.
3. **Compile the declaration once** at definition time into a cheap runtime plan.
4. **Swap/normalize the backend** underneath without changing the surface.
5. Always leave an **escape hatch** down to the lower layer (SQLModel → raw SQLAlchemy; FastAPI → `add_api_route`).

fluxds's "one primitive" = **a declared runtime collection whose ordering/indexing/eviction policy is part of the class.**

---

## 2. Answer to "inner code first, then abstraction?" — Yes. Five layers.

Build bottom-up. Each layer is usable on its own; each higher layer is pure sugar over the one below.

```
L4  Adapters        source=/sink=  (Postgres, Redis, list, iterator)   ← integrability
L3  Sugar           decorators, compose(), pipeline DSL, @skeleton      ← ergonomics
L2  FluxModel       declarative inheritance surface (the "Pydantic" skin) ← THE PRIMITIVE
L1  FluxBase        protocol wrapper: push/next/peek/swap/pipe + keyfn   ← functional core
L0  Backends        pure mechanics: heap, deque, BIT, treap…            ← the ~25 structures
```

- **L0 Backends (inner core / mechanics).** A `Backend` protocol — `insert`, `extract`,
  `peek`, `bulk_load`, `__len__`, `__iter__` — over opaque keyed items. No fields, no sugar.
  `MinHeap`/`MaxHeap` are just `BinaryHeapBackend(reverse=False/True)` here.
- **L1 FluxBase (use it like a plain object).** Wraps a backend + a **key function** + strategy
  state. Exposes the 5 ops + `swap_cost`. Knows nothing about user classes. This is the
  "reach for it before you need a class" layer (like a `dict` before a dataclass).
- **L2 FluxModel (the heart — §3).** Metaclass collects annotations + a policy block, compiles a
  plan once, binds a backend. This is what users inherit.
- **L3 Sugar.** Decorators (`@order_by`, `@indexed`, `@bounded`, `@expires`), `compose()`,
  the pipeline DSL, `@skeleton`. Nothing here is load-bearing; it's all expressible via L2.
- **L4 Adapters.** Move a *working set* across the storage boundary. The core never talks to a DB.

> **Build order = exactly your instinct:** get L0+L1 working as plain functions/objects and
> benchmark the O(1) swap claim. *Then* put the FluxModel skin on top. *Then* decorators/adapters.

---

## 3. FluxModel — the inheritance surface (the part that matters most)

There are **two** inheritance points, for two kinds of "custom data structure":

### 3a. Custom *element + policy* (the common, Pydantic-like case)

```python
from fluxds import FluxModel, Order

class Task(FluxModel):
    id: int
    priority: int
    deadline: float

    class flux:                    # policy block (cf. Pydantic's model_config / Meta)
        order_by = "priority"      # extraction key
        order    = Order.MIN       # min-first
        index    = ("id",)         # O(1) lookup + delete by id
        bounded  = 1000            # keep at most 1000 (auto-evict worst)
        expires  = "deadline"      # drop when time.time() > deadline
```

```python
q = Task.collection()             # a live runtime structure OF Tasks
q.push(Task(id=1, priority=5, deadline=t1))
q.push(Task(id=2, priority=2, deadline=t2))

next(q)        # -> Task(id=2)    (min priority, no negation tricks)
q[1]           # -> Task(id=1)    O(1) by index
1 in q         # membership via index
q.swap(order=Order.MAX)           # O(1) strategy flip — same array
```

**Why this is useful, not fancy:** the user wrote *zero* heap code, no `-val` max-heap hack,
no second dict for lookup, no manual eviction loop, no TTL bookkeeping. They declared intent.
That is the Pydantic value-prop, applied to runtime data structures.

### 3b. Custom *structure/backend* (when you genuinely need a new DS)

Inherit the backend base, implement 4 primitives — get swap/compose/pipe/iter **for free**:

```python
from fluxds import FluxBackend

class IntervalTree(FluxBackend):
    provides = {"overlaps": "O(log n + k)"}   # declare owned ops + complexity

    def insert(self, item): ...
    def extract(self):      ...
    def peek(self):         ...
    def bulk_load(self, items): ...
    def overlaps(self, lo, hi): ...           # the novel op
```

Now `IntervalTree` can be `.swap()`ped to/from, `compose()`d with a `HashIndex`, or dropped in
as a skeleton frontier — without writing any of that glue.

### 3c. How the metaclass works (grounded in Pydantic/SQLModel internals)

Like Pydantic's `ModelMetaclass` collecting `model_fields`, the FluxModel metaclass — **at class
definition time** —
1. collects annotations → field schema;
2. reads the `flux:` policy → builds the **key function**, picks the backend, layers index/eviction/expiry;
3. **compiles this once** into a runtime "plan". `push`/`next` just execute the plan (cheap),
   the same way FastAPI builds its dependency tree once at registration.

### 3d. The SQLModel move (DB integrability without leaking storage in)

SQLModel proved you can make **one class be both** a validated data model and a DB table.
fluxds should mirror this: a `FluxModel` element can *also* be a validation model at the
ingest/API boundary, then operate in the runtime DS — same class, no re-declaration.

**Recommendation (a real decision to make):** keep the **core zero-dependency** (annotations +
`dataclass_transform` for IDE/type-checker support), and ship an **optional Pydantic adapter** so
that *if* Pydantic is installed, a `FluxModel` interops with it for validation at the boundary.
Rationale: stays light and fast to install; doesn't force a heavy dep; still gives the
"validate on the way in, operate in memory" story where it matters.

---

## 4. Runtime-data framing & DB integrability (Layer 4)

The core operates on the **working set**. Adapters move data across the boundary; the core never
opens a connection itself (same discipline that keeps LiteLLM's core clean while wrapping 100 providers).

```python
# pull a working set from Postgres, operate in-memory, flush results out
tasks = Task.collection(source=postgres("SELECT * FROM tasks WHERE status='open'"))
top20 = tasks.window(20)              # top 20 by the declared policy
top20.sink(redis("leaderboard"))     # push results back out
```

`source` does a `bulk_load` (build the structure in one shot, cheaper than N pushes).
`sink` drains in policy order. Backends for adapters: `list`/iterator, Postgres, Redis, later S3/parquet.
**Boundary rule:** if it touches I/O, it's an adapter, not the core.

---

## 5. Where this earns its keep — LLD & system design

This is the "is it actually useful" test. Classic LLD problems collapse to a few declarations:

| LLD / system-design problem | fluxds expression |
|---|---|
| **LRU cache** | `flux: bounded=N, eviction="lru", index=("key",)` |
| **Rate limiter (sliding window)** | `compose(ExpiryQueue, FenwickTree)`; `count(window=60)` |
| **Real-time leaderboard** | `order_by="score", index=("player",), bounded=100`; `rank(player)` |
| **Job scheduler that evolves** | `declare_swaps=["fifo","priority","deadline"]`; flip strategy O(1) |
| **Median of a stream** | `MedianStream` backend; `peek()` = live median |
| **Notification dedup / fan-out** | compose a `BloomFilter` layer |
| **Dependency / task runner** | `@skeleton.frontier_expansion` over a graph frontier |

### Worked example — LRU cache, before vs after

```python
# BEFORE (hand-rolled): OrderedDict + manual move-to-end + manual cap + manual TTL
from collections import OrderedDict
class LRU:
    def __init__(self, cap): self.cap, self.d = cap, OrderedDict()
    def get(self, k):
        if k not in self.d: return None
        self.d.move_to_end(k); return self.d[k]
    def put(self, k, v):
        if k in self.d: self.d.move_to_end(k)
        self.d[k] = v
        if len(self.d) > self.cap: self.d.popitem(last=False)
    # ...and you still have no TTL, no metrics, no swap to LFU later.

# AFTER (fluxds): declare it
class Entry(FluxModel):
    key: str
    value: object
    class flux:
        index    = ("key",)
        bounded  = 1000
        eviction = "lru"        # swap to "lfu" later = one word
        expires  = 300          # 5-min TTL, free
```

The candidate now spends their LLD interview on the *design*, not on re-deriving an eviction loop.

---

## 6. Agentic use (the "what's coming" angle)

Agents are mostly **operating on a small runtime working set** — this is fluxds's home turf, and it
is *complementary* to LangGraph (LangGraph wraps control flow as a graph; fluxds wraps the
frontier/working-set as a swappable DS).

| Agent need | fluxds |
|---|---|
| Tool-call / task queue | priority `FluxModel` |
| Bounded context / memory buffer | `bounded + eviction="recency"` |
| Seen-set / observation dedup | `BloomFilter` / `HashSet` layer |
| Planning search (ReAct / Tree-of-Thought / beam) | `@skeleton.frontier_expansion`; **swap frontier = swap search strategy** (BFS plan ↔ best-first ↔ beam) |

---

## 7. Decorators (mirroring FastAPI: register at definition)

```python
# 1. Class decorators as an alternative to the `flux:` block
@order_by("priority", Order.MIN)
@indexed("id")
@bounded(1000)
class Task(FluxModel):
    id: int
    priority: int

# 2. Skeleton hooks — the decorated function IS the expand hook
@skeleton.frontier_expansion(frontier=Queue())
def crawl(node):
    return node.links

# 3. Register a custom op on a backend
@IntervalTree.operation("overlaps", cost="O(log n + k)")
def overlaps(self, lo, hi): ...
```

**FastAPI lesson:** a decorator must do its analysis **once at decoration time** (build the plan),
never re-derive per call.

---

## 8. Recommended build plan (revises Doc 1's roadmap)

1. **L0+L1 first.** `Backend` protocol + `BinaryHeapBackend` + `DequeBackend`; `FluxBase` with
   push/next/peek/swap/swap_cost/pipe + keyfn. Ship `MinHeap`/`MaxHeap`/`DEPQ` as presets.
   **Benchmark the O(1) strategy-swap claim here** — that's the proof of concept.
2. **L2 FluxModel.** Metaclass: annotations + `flux:` policy → compiled plan → bound backend.
   `dataclass_transform` for IDE support. `.collection()` factory.
3. **Index / eviction / expiry layers** + `compose()`.
4. **L4 adapters:** list/iterator + Postgres + Redis `source=/sink=`.
5. **L3 skeletons + pipeline DSL**, then PyPI.

> Net change from Doc 1: the **named structures move down to backends**; the **FluxModel becomes
> the product**. Everything in Doc 1 still gets built — it just stops being the thing users see first.

---

### Sources
- LangGraph architecture: https://deepwiki.com/ ; https://latenode.com/blog/ai-frameworks-technical-infrastructure/langgraph-multi-agent-orchestration/langgraph-ai-framework-2025-complete-architecture-guide-multi-agent-orchestration-analysis
- LiteLLM unified interface: https://github.com/BerriAI/litellm ; https://docs.litellm.ai/docs/routing
- Pydantic metaclass/validation: https://docs.pydantic.dev/latest/concepts/models/ ; https://pydantic.dev/docs/validation/latest/internals/architecture/
- FastAPI routing/decorators: https://deepwiki.com/fastapi/fastapi/2.1-application-and-routing-system ; https://fastapi.tiangolo.com/reference/apirouter/
- SQLModel = Pydantic + SQLAlchemy: https://sqlmodel.tiangolo.com/features/
- dataclass_transform (PEP 681): https://peps.python.org/pep-0681/
