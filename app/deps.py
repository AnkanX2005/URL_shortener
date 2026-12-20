"""FastAPI dependencies: small functions FastAPI calls to hand objects to endpoints."""
from collections.abc import Iterator

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from app.config import Settings


def get_db(request: Request) -> Iterator[Session]:
    """One DB session per request, always closed afterwards.

    A Session only opens a connection when first used, so a redirect served
    entirely from the Redis cache never touches the database.
    """
    db = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()


def client_ip(request: Request, settings: Settings) -> str:
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()  # left-most = original client
    return request.client.host if request.client else "unknown"


def limit(bucket: str, setting_name: str):
    """Build a dependency that returns HTTP 429 when the caller exceeds the configured limit."""

    def dependency(request: Request) -> None:
        settings: Settings = request.app.state.settings
        allowed, retry_after = request.app.state.rate_limiter.check(
            bucket, client_ip(request, settings), getattr(settings, setting_name)
        )
        if not allowed:
            raise HTTPException(429, "Too many requests", headers={"Retry-After": str(retry_after)})

    return dependency


create_rate_limit = limit("create", "create_rate_limit")
redirect_rate_limit = limit("redirect", "redirect_rate_limit")
