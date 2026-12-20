"""Application entry point: builds the FastAPI app and wires every module together."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import redis
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.bootstrap import bootstrap
from app.cache import LinkCache
from app.config import Settings, get_settings
from app.database import make_engine, make_session_factory
from app.id_generator import IdAllocator
from app.rate_limiter import RateLimiter
from app.redis_client import make_redis
from app.routers import api, redirect

STATIC_DIR = Path(__file__).parent / "static"


def create_app(
    settings: Settings | None = None,
    redis_client: redis.Redis | None = None,
    engine: Engine | None = None,
) -> FastAPI:
    """App factory: tests pass in fakes (fake Redis, in-memory DB); production passes nothing."""
    settings = settings or get_settings()
    redis_client = redis_client or make_redis(settings.redis_url)
    engine = engine or make_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if settings.auto_create_tables:
            bootstrap(engine, redis_client, settings)
        yield

    app = FastAPI(title="URL Shortener with Analytics", version="1.0.0", lifespan=lifespan)

    # Shared objects live on app.state; request handlers read them from there.
    app.state.settings = settings
    app.state.redis = redis_client
    app.state.session_factory = make_session_factory(engine)
    app.state.cache = LinkCache(redis_client, settings.cache_ttl_seconds, settings.negative_cache_ttl_seconds)
    app.state.rate_limiter = RateLimiter(redis_client, settings.rate_limit_window_seconds)
    app.state.allocator = IdAllocator(redis_client, settings.id_block_size, settings.id_offset)

    @app.get("/health", include_in_schema=False)
    def health():
        status = {"database": "ok", "redis": "ok"}
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:
            status["database"] = "down"
        try:
            redis_client.ping()
        except redis.RedisError:
            status["redis"] = "down"
        healthy = all(v == "ok" for v in status.values())
        return JSONResponse(status, status_code=200 if healthy else 503)

    @app.get("/dashboard", include_in_schema=False)
    def dashboard():
        return FileResponse(STATIC_DIR / "dashboard.html")

    app.include_router(api.router)
    app.include_router(redirect.router)  # LAST: its /{code} pattern matches almost anything
    return app


logging.basicConfig(level=logging.INFO)
app = create_app()
