"""Click-logging worker: a separate process that drains the Redis queue into the database.

Run with:  python -m app.worker
"""
import json
import logging
import signal
import threading
import time
from datetime import datetime

import redis
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.database import make_engine, make_session_factory
from app.models import Click
from app.redis_client import make_redis
from app.user_agent import parse_device, parse_referrer_host

log = logging.getLogger("worker")


def parse_event(raw: str) -> Click | None:
    """Convert one JSON queue message into a Click row (None if the message is malformed)."""
    try:
        data = json.loads(raw)
        return Click(
            link_id=int(data["link_id"]),
            clicked_at=datetime.fromisoformat(data["ts"]),
            referrer=parse_referrer_host(data.get("referrer")),
            device=parse_device(data.get("user_agent")),
        )
    except (ValueError, KeyError, TypeError):
        log.warning("dropping malformed click event: %.100s", raw)
        return None


def fetch_batch(client: redis.Redis, queue_key: str, max_items: int, timeout: int) -> list[str]:
    """Block up to `timeout` s for one event, then grab up to max_items-1 more without waiting."""
    first = client.brpop(queue_key, timeout=timeout)
    if first is None:
        return []
    items = [first[1]]
    if max_items > 1:
        more = client.rpop(queue_key, max_items - 1)
        if more:
            items.extend(more)
    return items


def process_batch(session_factory: "sessionmaker[Session]", raw_items: list[str]) -> int:
    """Insert many events in ONE transaction (far cheaper than one insert per click)."""
    clicks = [c for c in (parse_event(r) for r in raw_items) if c is not None]
    if not clicks:
        return 0
    with session_factory() as db:
        db.add_all(clicks)
        db.commit()
    return len(clicks)


def run(settings: Settings | None = None, stop: threading.Event | None = None) -> None:
    settings = settings or get_settings()
    stop = stop or threading.Event()
    client = make_redis(settings.redis_url)
    session_factory = make_session_factory(make_engine(settings.database_url))
    log.info("worker started, listening on %s", settings.click_queue_key)

    while not stop.is_set():
        items: list[str] = []
        try:
            items = fetch_batch(
                client, settings.click_queue_key, settings.worker_batch_size, settings.worker_poll_timeout
            )
            if items:
                saved = process_batch(session_factory, items)
                log.info("stored %d clicks", saved)
        except SQLAlchemyError:
            log.exception("database error; returning %d events to the queue", len(items))
            if items:
                client.rpush(settings.click_queue_key, *items)  # back to the consuming end
            time.sleep(2)
        except redis.RedisError:
            log.exception("redis error; retrying shortly")
            time.sleep(2)
    log.info("worker stopped")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    stop_event = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop_event.set())  # finish the current batch, then exit
    run(stop=stop_event)
