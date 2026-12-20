"""Collision-free unique IDs across many app servers (range allocation).

Redis holds one shared counter. Each app instance atomically reserves a *block*
of IDs (e.g. 1000) with INCRBY, then hands them out from memory with no
network call. Two instances can never receive the same block.
"""
import threading

import redis

COUNTER_KEY = "id:counter"


class IdAllocator:
    def __init__(self, client: redis.Redis, block_size: int, offset: int = 0):
        self._redis = client
        self._block_size = block_size
        self._offset = offset
        self._lock = threading.Lock()  # endpoints run in many threads
        self._next = 0
        self._end = 0  # exclusive end of the currently reserved block

    def next_id(self) -> int:
        with self._lock:
            if self._next >= self._end:
                new_counter = self._redis.incrby(COUNTER_KEY, self._block_size)  # atomic
                self._end = new_counter
                self._next = new_counter - self._block_size
            value = self._next
            self._next += 1
            return self._offset + value

    def ensure_counter_at_least(self, floor: int) -> None:
        """Safety net: if Redis lost its data, never hand out IDs already used in the DB."""
        current = int(self._redis.get(COUNTER_KEY) or 0)
        if current < floor:
            self._redis.set(COUNTER_KEY, floor)
