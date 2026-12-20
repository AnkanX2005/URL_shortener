"""Redis cache for hot links (cache-aside pattern) with fail-open behaviour."""
import json
import logging
from dataclasses import dataclass
from datetime import datetime

import redis

from app.models import utcnow

log = logging.getLogger(__name__)

NEGATIVE = "__none__"  # stored for codes that do not exist (stops repeated DB lookups)


@dataclass(frozen=True)
class CachedLink:
    id: int
    long_url: str


class LinkCache:
    def __init__(self, client: redis.Redis, ttl: int, negative_ttl: int):
        self._redis = client
        self._ttl = ttl
        self._negative_ttl = negative_ttl

    @staticmethod
    def _key(code: str) -> str:
        return f"url:{code}"

    def get(self, code: str) -> tuple[bool, CachedLink | None]:
        """Returns (hit, link). (True, None) means 'we know this code does not exist'."""
        try:
            raw = self._redis.get(self._key(code))
        except redis.RedisError:
            log.warning("cache read failed; falling back to DB")
            return False, None
        if raw is None:
            return False, None
        if raw == NEGATIVE:
            return True, None
        data = json.loads(raw)
        return True, CachedLink(id=data["id"], long_url=data["long_url"])

    def set(self, code: str, link_id: int, long_url: str, expires_at: datetime | None = None) -> None:
        ttl = self._ttl
        if expires_at is not None:  # never cache beyond the link's own expiry
            ttl = min(ttl, int((expires_at - utcnow()).total_seconds()))
        if ttl <= 0:
            return
        try:
            self._redis.set(self._key(code), json.dumps({"id": link_id, "long_url": long_url}), ex=ttl)
        except redis.RedisError:
            log.warning("cache write failed")

    def set_negative(self, code: str) -> None:
        try:
            self._redis.set(self._key(code), NEGATIVE, ex=self._negative_ttl)
        except redis.RedisError:
            log.warning("negative cache write failed")

    def delete(self, code: str) -> None:
        try:
            self._redis.delete(self._key(code))
        except redis.RedisError:
            log.warning("cache delete failed")
