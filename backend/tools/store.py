"""Thread-safe, bounded store of this process's investigation payloads."""
from collections import OrderedDict
from threading import Lock
from typing import Any
import uuid

MAX_INVESTIGATIONS = 20


class InvestigationStore:
    def __init__(self, capacity: int = MAX_INVESTIGATIONS):
        if capacity < 1:
            raise ValueError('capacity must be positive')
        self.capacity = capacity
        self._items: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = Lock()

    def put(self, payload: dict[str, Any]) -> str:
        identifier = uuid.uuid4().hex[:12]
        with self._lock:
            self._items[identifier] = payload
            while len(self._items) > self.capacity:
                self._items.popitem(last=False)
        return identifier

    def get(self, identifier: str) -> dict[str, Any] | None:
        with self._lock:
            return self._items.get(identifier)

    def latest(self) -> tuple[str, dict[str, Any]] | None:
        with self._lock:
            if not self._items:
                return None
            identifier = next(reversed(self._items))
            return identifier, self._items[identifier]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)


INVESTIGATIONS = InvestigationStore()
