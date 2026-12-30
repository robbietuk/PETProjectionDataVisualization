# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
from __future__ import annotations

import weakref
from collections.abc import Hashable
from dataclasses import dataclass
from itertools import count
from typing import Generic, Protocol, TypeVar

V = TypeVar("V")


def _nbytes(value: object) -> int:
    return int(getattr(value, "nbytes", 0))


@dataclass(slots=True)
class _Entry(Generic[V]):
    value: V
    tick: int  # last use, on the budget's clock
    spare: bool  # kept only because there was room: dropped before anything else


class _Evictable(Protocol):
    """What ``ByteBudget`` needs from a cache, whatever the type of its values."""

    pinned: Hashable | None

    @property
    def nbytes(self) -> int: ...

    def entries(self) -> list[tuple[Hashable, bool, int, int]]: ...

    def drop(self, key: Hashable) -> None: ...


class ByteBudget:
    """One byte limit shared by several ``LRUCache`` objects.

    When the caches together hold more than ``max_bytes``, entries are dropped until they fit again:
    first the spare ones (see ``LRUCache.keep_spare``), then the least recently used *across all caches*.
    The entry that was just added and the pinned entries are never dropped, so what is in use can be
    larger than the whole budget. ``max_bytes=None`` means no byte limit.

    The caches are held weakly: they refer to their budget, and a cycle would keep the arrays of a data
    set that nothing uses alive until Python's cyclic garbage collector happens to run.
    """

    def __init__(self, max_bytes: int | None) -> None:
        if max_bytes is not None and max_bytes < 0:
            raise ValueError("max_bytes must be >= 0")
        self.max_bytes = max_bytes
        self._caches: weakref.WeakSet[_Evictable] = weakref.WeakSet()
        self._clock = count()

    @property
    def nbytes(self) -> int:
        """Bytes held by all caches sharing this budget."""
        return sum(c.nbytes for c in self._caches)

    def set_limit(self, max_bytes: int | None) -> None:
        """Another ``max_bytes``. A smaller one drops entries at once."""
        if max_bytes is not None and max_bytes < 0:
            raise ValueError("max_bytes must be >= 0")
        self.max_bytes = max_bytes
        self.enforce()

    def tick(self) -> int:
        """The next time on the clock that orders the entries by last use."""
        return next(self._clock)

    def enforce(self, newest: _Evictable | None = None, key: Hashable = None) -> None:
        """Drop entries until the rest fits, but not ``key`` of ``newest`` (the entry just added)."""
        if self.max_bytes is None or self.nbytes <= self.max_bytes:
            return
        victims = [
            ((not spare, tick), c, k)
            for c in self._caches
            for k, spare, tick, _ in c.entries()
            if k != c.pinned and not (c is newest and k == key)
        ]
        for _, cache, k in sorted(victims, key=lambda v: v[0]):
            cache.drop(k)
            if self.nbytes <= self.max_bytes:
                return

    def drop_unpinned(self) -> None:
        """Drop everything that is not in use, whatever the limit."""
        for cache in self._caches:
            for k, *_ in cache.entries():
                if k != cache.pinned:
                    cache.drop(k)

    def make_room(self, size: int, cache: _Evictable | None = None, before: int | None = None) -> bool:
        """Whether ``size`` more bytes fit, after dropping entries of ``cache`` if that is needed and enough
        (nothing is dropped when it is not): spare ones first, then the least recently used, and
        only those last used before ``before`` (a ``tick``)."""
        if self.max_bytes is None:
            return True
        excess = self.nbytes + size - self.max_bytes
        if excess <= 0:
            return True
        if cache is None:
            return False
        victims = [
            (not spare, tick, k, nbytes)
            for k, spare, tick, nbytes in cache.entries()
            if k != cache.pinned and (before is None or tick < before)
        ]
        if sum(v[3] for v in victims) < excess:
            return False
        for _, _, k, nbytes in sorted(victims, key=lambda v: v[:2]):
            cache.drop(k)
            excess -= nbytes
            if excess <= 0:
                break
        return True


class LRUCache(Generic[V]):
    """Small least-recently-used cache, bounded by entry count and by total bytes (both optional).

    Bytes count ``value.nbytes`` (numpy arrays). Give ``max_bytes`` for a budget of its own, or a shared
    ``budget`` to bound several caches together. The most recently added entry is always kept, even if
    it alone exceeds the budget, so a single large segment can still be displayed. So is the entry whose
    key is ``pinned``. With ``counted=False`` the entries count as 0 bytes: for arrays that stay in memory
    whether they are in the cache or not.
    """

    def __init__(
        self,
        maxsize: int | None = None,
        max_bytes: int | None = None,
        budget: ByteBudget | None = None,
        *,
        counted: bool = True,
    ) -> None:
        if maxsize is not None and maxsize < 1:
            raise ValueError("maxsize must be >= 1")
        if max_bytes is not None and budget is not None:
            raise ValueError("give max_bytes or a shared budget, not both")
        self.maxsize = maxsize
        self._counted = counted
        self.pinned: Hashable | None = None  # the key of an entry that is in use, never dropped
        self.budget = budget if budget is not None else ByteBudget(max_bytes)
        self._d: dict[Hashable, _Entry[V]] = {}
        self._bytes = 0
        self.budget._caches.add(self)

    @property
    def max_bytes(self) -> int | None:
        return self.budget.max_bytes

    @property
    def nbytes(self) -> int:
        return self._bytes

    def _size(self, value: V) -> int:
        return _nbytes(value) if self._counted else 0

    def get(self, key: Hashable) -> V | None:
        """The value for ``key`` (and mark it as just used, not spare), or None."""
        entry = self._d.get(key)
        if entry is None:
            return None
        entry.tick, entry.spare = self.budget.tick(), False
        return entry.value

    def peek(self, key: Hashable) -> V | None:
        """The value for ``key`` without changing its place in the eviction order, or None."""
        entry = self._d.get(key)
        return None if entry is None else entry.value

    def touch(self, key: Hashable) -> None:
        """Mark ``key`` as just used if it is there; a spare entry stays spare."""
        entry = self._d.get(key)
        if entry is not None:
            entry.tick = self.budget.tick()

    def put(self, key: Hashable, value: V) -> None:
        self._store(key, value, spare=False)
        if self.maxsize is not None and len(self._d) > self.maxsize:
            victims = [k for k in self._d if k != key and k != self.pinned]
            if victims:
                self.drop(min(victims, key=lambda k: (not self._d[k].spare, self._d[k].tick)))
        self.budget.enforce(self, key)

    def keep_spare(self, key: Hashable, value: V) -> bool:
        """Add an entry that may be useful later, only if there is room for it (see ``ByteBudget.make_room``);
        returns whether it was added. It is dropped before any entry that was asked for (``put`` or ``get``)."""
        if key in self._d or (self.maxsize is not None and len(self._d) >= self.maxsize):
            return False
        if not self.budget.make_room(self._size(value)):
            return False
        self._store(key, value, spare=True)
        return True

    def _store(self, key: Hashable, value: V, spare: bool) -> None:
        self.drop(key)
        self._d[key] = _Entry(value, self.budget.tick(), spare)
        self._bytes += self._size(value)

    def drop(self, key: Hashable) -> None:
        """Remove ``key`` if it is there."""
        entry = self._d.pop(key, None)
        if entry is not None:
            self._bytes -= self._size(entry.value)

    def entries(self) -> list[tuple[Hashable, bool, int, int]]:
        """(key, whether it is spare, last use, bytes) of every entry, for ``ByteBudget``."""
        return [(k, e.spare, e.tick, self._size(e.value)) for k, e in self._d.items()]

    def clear(self) -> None:
        self._d.clear()
        self._bytes = 0

    def __len__(self) -> int:
        return len(self._d)

    def __contains__(self, key: Hashable) -> bool:
        return key in self._d
