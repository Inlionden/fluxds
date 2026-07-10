"""
fluxds.ratelimit -- a sliding-window rate limiter, expressed as a fluxds-style
structure. allow()/count() are O(1) amortised; memory is O(limit) per key.

Tiers / per-model sub-limits compose: wrap several SlidingWindows behind a
TieredLimiter that only admits a request when every window admits it.
"""

from __future__ import annotations
from collections import deque, defaultdict


class SlidingWindow:
    def __init__(self, window, limit):
        self.window = window
        self.limit = limit
        self._events = defaultdict(deque)

    def _trim(self, key, now):
        dq = self._events[key]
        cutoff = now - self.window
        while dq and dq[0] <= cutoff:
            dq.popleft()
        return dq

    def allow(self, key, now):
        dq = self._trim(key, now)
        if len(dq) < self.limit:
            dq.append(now)
            return True
        return False

    def count(self, key, now):
        return len(self._trim(key, now))


class TieredLimiter:
    """Admit only when every named tier admits. Each tier keys differently.

        hub = TieredLimiter({
            "user":  (SlidingWindow(60, 100), lambda r: r["user"]),
            "model": (SlidingWindow(60, 20),  lambda r: r["model"]),
        })
        hub.allow({"user": "alice", "model": "gpt-4"}, now=t)
    """

    def __init__(self, tiers):
        self.tiers = tiers                       # name -> (SlidingWindow, key_fn)

    def allow(self, request, now):
        # check all tiers WITHOUT consuming, then consume only if all pass
        for win, keyfn in self.tiers.values():
            if win.count(keyfn(request), now) >= win.limit:
                return False
        for win, keyfn in self.tiers.values():
            win.allow(keyfn(request), now)
        return True
