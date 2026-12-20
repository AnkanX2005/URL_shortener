"""Producer side of the click pipeline: push an event onto a Redis list (O(1), non-blocking)."""
import json
import logging

import redis

from app.models import utcnow

log = logging.getLogger(__name__)


def enqueue_click(
    client: redis.Redis, queue_key: str, link_id: int, referrer: str | None, user_agent: str | None
) -> bool:
    """Never raises: losing one analytics event must not break a redirect."""
    event = {
        "link_id": link_id,
        "ts": utcnow().isoformat(),
        "referrer": referrer,
        "user_agent": user_agent,
    }
    try:
        client.lpush(queue_key, json.dumps(event))
        return True
    except redis.RedisError:
        log.warning("could not enqueue click for link %s", link_id)
        return False
