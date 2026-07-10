"""
fluxds.collection -- L1, the live runtime structure. A facade over a backend
plus an O(1) index and a bounded policy. Operations that the chosen backend
cannot serve raise UnsupportedOperation with a pointer to recommend()/structure=.
"""

from __future__ import annotations

from .backends import Backend, make_backend, UnsupportedOperation


class Collection:
    def __init__(self, model, *, structure=None, order=None, source=None):
        p = model.__flux_policy__
        self.model = model
        self.keyfn = p.keyfn
        self.order = order or p.order
        self.index_fields = p.index
        self.primary = self.index_fields[0] if self.index_fields else None
        self.bound = p.bounded

        self.backend = make_backend(structure or p.structure, self.order)
        self._index = {f: {} for f in self.index_fields}
        self._handle = {}                      # primary value -> backend handle

        if source is not None:
            self.extend(source)

    # -- writes ---------------------------------------------------------------
    def push(self, item):
        handle = self.backend.insert(self.keyfn(item), item)
        for f in self.index_fields:
            self._index[f][getattr(item, f)] = item
        if self.primary is not None:
            self._handle[getattr(item, self.primary)] = handle
        if self.bound is not None and len(self.backend) > self.bound:
            self._forget(self.backend.pop_worst())
        return item

    def extend(self, items):
        for it in items:
            self.push(it)
        return self

    def _forget(self, item):
        if item is None:
            return
        for f in self.index_fields:
            self._index[f].pop(getattr(item, f), None)
        if self.primary is not None:
            self._handle.pop(getattr(item, self.primary), None)

    def pop(self):
        """Remove and return the extremal item (or None when empty)."""
        item = self.backend.pop_best()
        if item is not None:
            self._forget(item)
        return item

    def delete(self, key):
        """Delete by primary index value. Returns True if present."""
        self._require_index("delete")
        item = self._index[self.primary].get(key)
        if item is None:
            return False
        self.backend.remove(self._handle.get(key))
        self._forget(item)
        return True

    def update(self, key, **changes):
        """Change fields of an indexed item, re-placing it under the new order."""
        self._require_index("update")
        item = self._index[self.primary][key]
        self.delete(key)
        for k, v in changes.items():
            setattr(item, k, v)
        return self.push(item)

    def swap(self, order):
        """Flip extraction order in O(1)."""
        self.backend.set_order(order)
        self.order = order
        return self

    def swap_structure(self, structure):
        """Migrate the SAME live data into a different backend structure, in
        place (O(n log n)). Your model, your objects, and the index are
        untouched -- only the underlying mechanics, and thus the cost vector,
        change. Use this when the workload outgrows the structure you started
        with: e.g. a heap is cheapest while you only pop the best, but the day
        you need rank()/top(k) you swap to 'sorted' without rewriting anything.
        """
        items = []
        while True:                       # drain the old backend (live items only)
            it = self.backend.pop_best()
            if it is None:
                break
            items.append(it)
        self.backend = make_backend(structure, self.order)
        self._handle = {}                 # handles are backend-specific; rebuild
        for it in items:
            handle = self.backend.insert(self.keyfn(it), it)
            if self.primary is not None:
                self._handle[getattr(it, self.primary)] = handle
        return self

    # -- reads ----------------------------------------------------------------
    def peek(self):
        return self.backend.peek_best()

    def __getitem__(self, key):
        self._require_index("[] lookup")
        return self._index[self.primary][key]

    def get(self, key, default=None):
        if self.primary is None:
            return default
        return self._index[self.primary].get(key, default)

    def __contains__(self, key):
        return self.primary is not None and key in self._index[self.primary]

    def by(self, field, value, default=None):
        """Lookup by ANY indexed field (not just the primary). O(1)."""
        if field not in self._index:
            raise UnsupportedOperation(
                f"no index on {field!r}; add it to `index = (...)` in the flux policy"
            )
        return self._index[field].get(value, default)

    def rank(self, key):
        """1-based position of an indexed item from the best end."""
        self._require_cap("rank", "rank")
        self._require_index("rank")
        return self.backend.position(self._handle[key])

    def top(self, k):
        """The k best items, best-first (non-destructive)."""
        self._require_cap("select", "top")
        return [self.backend.select(i) for i in range(1, min(k, len(self)) + 1)]

    def around(self, key, radius=1):
        """Items within `radius` ranks of an indexed item: [(rank, item), ...]."""
        self._require_cap("select", "around")
        self._require_index("around")
        pos = self.rank(key)
        lo, hi = max(1, pos - radius), min(len(self), pos + radius)
        return [(i, self.backend.select(i)) for i in range(lo, hi + 1)]

    def ordered(self):
        """Iterate all items best -> worst (non-destructive)."""
        self._require_cap("ordered", "ordered")
        return self.backend.iter_ordered()

    # -- iteration drains in order (like next() in the prototype) -------------
    def __iter__(self):
        return self

    def __next__(self):
        item = self.pop()
        if item is None:
            raise StopIteration
        return item

    def __len__(self):
        return len(self.backend)

    def __bool__(self):
        return len(self.backend) > 0

    # -- analysis -------------------------------------------------------------
    def swot(self, target_structure):
        from .complexity import swot
        catalog_name = {"heap": "binary_heap", "sorted": "skiplist"}.get(
            self.backend.name, self.backend.name)
        tgt = {"heap": "binary_heap", "sorted": "skiplist"}.get(
            target_structure, target_structure)
        return swot(catalog_name, tgt)

    # -- custom-op delegation ---------------------------------------------------
    def __getattr__(self, name):
        """Public methods a custom backend defines beyond the core Backend
        contract (its `provides` ops) are reachable directly on the collection:
        if the backend has peek_max(), then collection.peek_max() just works."""
        if name.startswith("_"):
            raise AttributeError(name)
        backend = self.__dict__.get("backend")
        if backend is not None:
            attr = getattr(type(backend), name, None)
            if callable(attr) and getattr(Backend, name, None) is None:
                return getattr(backend, name)
        extras = sorted(getattr(backend, "provides", {})) if backend else []
        raise AttributeError(
            f"'{type(self).__name__}' has no attribute {name!r}"
            + (f"; backend '{backend.name}' additionally provides: {extras}" if extras else "")
        )

    # -- guards ---------------------------------------------------------------
    def _require_cap(self, cap, opname):
        if cap not in self.backend.caps:
            raise UnsupportedOperation(
                f"{opname}() needs an order-statistic backend, but this "
                f"collection uses structure='{self.backend.name}'. "
                f"Declare `structure = 'sorted'` in the flux policy "
                f"(or call {self.model.__name__}.recommend(workload))."
            )

    def _require_index(self, opname):
        if self.primary is None:
            raise UnsupportedOperation(
                f"{opname} needs an index; add `index = ('<field>',)` to the flux policy."
            )
