"""One-time startup tasks: create tables and make sure the ID counter is safe."""
import redis
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import Base
from app.id_generator import IdAllocator
from app.models import Link


def bootstrap(engine: Engine, redis_client: redis.Redis, settings: Settings) -> None:
    Base.metadata.create_all(engine)  # no-op for tables that already exist
    with Session(engine) as db:
        max_id = db.scalar(select(func.max(Link.id)))
    if max_id is not None:
        allocator = IdAllocator(redis_client, settings.id_block_size, settings.id_offset)
        allocator.ensure_counter_at_least(max_id - settings.id_offset + 1)
