"""
fluxds.model -- L2, the declarative surface you inherit (our own base, no Pydantic).

Declare a runtime collection like a data class, with a nested `flux:` policy block::

    class Task(FluxModel):
        id: int
        priority: int
        class flux:
            order_by = "priority"      # field name or callable(item) -> key
            order    = "min"           # "min" | "max"
            index    = ("id",)         # O(1) lookup / delete by these fields
            structure = "heap"         # "heap" (default) | "sorted" (rank/top-k)
            bounded  = 1000            # keep at most N (evicts the worst)

A metaclass reads the annotations + policy once, at class-definition time, and
compiles them into a cheap plan. `Task.collection()` returns a live structure.
"""

from __future__ import annotations
import operator


class Order:
    MIN = "min"
    MAX = "max"


class Policy:
    __slots__ = ("keyfn", "order_by", "order", "index", "structure", "bounded")

    def __init__(self, keyfn, order_by, order, index, structure, bounded):
        self.keyfn = keyfn
        self.order_by = order_by
        self.order = order
        self.index = index
        self.structure = structure
        self.bounded = bounded


def _compile_policy(flux):
    order_by  = getattr(flux, "order_by", None)
    order     = getattr(flux, "order", Order.MIN)
    index     = getattr(flux, "index", ())
    structure = getattr(flux, "structure", "heap")
    bounded   = getattr(flux, "bounded", None)

    if order_by is None:
        keyfn = lambda x: x
    elif callable(order_by):
        keyfn = order_by
    else:
        keyfn = operator.attrgetter(order_by)

    if isinstance(index, str):
        index = (index,)

    if order not in (Order.MIN, Order.MAX):
        raise ValueError(f"order must be 'min' or 'max', got {order!r}")

    return Policy(keyfn, order_by, order, tuple(index), structure, bounded)


class FluxMeta(type):
    def __new__(mcs, name, bases, ns):
        cls = super().__new__(mcs, name, bases, ns)
        fields = {}
        for base in reversed(cls.__mro__):
            for k in getattr(base, "__annotations__", {}):
                if not k.startswith("_"):
                    fields[k] = None
        cls.__flux_fields__ = tuple(fields)
        cls.__flux_policy__ = _compile_policy(ns.get("flux", None))
        return cls


class FluxModel(metaclass=FluxMeta):
    def __init__(self, **kw):
        unknown = set(kw) - set(self.__flux_fields__)
        if unknown:
            raise TypeError(f"{type(self).__name__} got unexpected field(s): {sorted(unknown)}")
        for f in self.__flux_fields__:
            setattr(self, f, kw.get(f))

    def __repr__(self):
        inner = ", ".join(f"{f}={getattr(self, f, None)!r}" for f in self.__flux_fields__)
        return f"{type(self).__name__}({inner})"

    @classmethod
    def collection(cls, source=None, *, structure=None, order=None):
        from .collection import Collection
        return Collection(cls, structure=structure, order=order, source=source)

    @classmethod
    def recommend(cls, workload, candidates=None):
        from .complexity import recommend
        return recommend(workload, candidates)
