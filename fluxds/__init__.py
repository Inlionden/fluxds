"""
fluxds -- flux data structures for Python.

Declare a runtime working-set like a data class; get ordering, indexing,
bounded eviction, O(1) order-swap and order-statistics for free; and let the
cost-vector engine tell you which backend your workload actually wants.

    from fluxds import FluxModel, Order

    class Task(FluxModel):
        id: int
        priority: int
        class flux:
            order_by = "priority"
            order    = Order.MIN
            index    = ("id",)

    q = Task.collection()
    q.push(Task(id=1, priority=5))
    q.pop()            # extract by priority
    q[1]               # O(1) lookup
    q.swap(Order.MAX)  # O(1)
"""

from .model import FluxModel, Order, Policy
from .collection import Collection
from .backends import (
    Backend, HeapBackend, SortedBackend, IndexableSkipList,
    UnsupportedOperation, make_backend, register_backend, BACKENDS,
)
from .complexity import swot, recommend, register_profile, CATALOG, Cost, Profile
from .ratelimit import SlidingWindow, TieredLimiter
from .compose import (
    compose, ComposedCollection, HashIndex, BloomFilter, ExpiryTTL, BoundedSize,
)

__version__ = "0.1.0"

__all__ = [
    "FluxModel", "Order", "Policy", "Collection",
    "Backend", "HeapBackend", "SortedBackend", "IndexableSkipList",
    "UnsupportedOperation", "make_backend", "register_backend", "BACKENDS",
    "swot", "recommend", "register_profile", "CATALOG", "Cost", "Profile",
    "SlidingWindow", "TieredLimiter",
    "compose", "ComposedCollection", "HashIndex", "BloomFilter", "ExpiryTTL", "BoundedSize",
    "__version__",
]
