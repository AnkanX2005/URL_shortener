"""Fixed-window rate limiter backed by Redis (shared by every app instance)."""
import logging
import time

import redis

log = logging.getLogger(__name__)


class RateLimiter:
    def __init__(self, client: redis.Redis, window_seconds: int):
        self._redis = client
        self._window = window_seconds

    def check(self, bucket: str, identity: str, limit: int) -> tuple[bool, int]:
        """Returns (allowed, retry_after_seconds). Fails open if Redis is unavailable."""
        now = int(time.time())
        window_id = now // self._window
        key = f"rl:{bucket}:{identity}:{window_id}"
        try:
            pipe = self._redis.pipeline()
            pipe.incr(key)
            pipe.expire(key, self._window + 1)  # key cleans itself up
            count, _ = pipe.execute()
        except redis.RedisError:
            log.warning("rate limiter unavailable; allowing request")
            return True, 0
        if count > limit:
            return False, self._window - (now % self._window)
        return True, 0
