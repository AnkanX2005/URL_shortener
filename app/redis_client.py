"""Factory for the Redis connection used by cache, rate limiter, ID allocator and queue."""
import redis


def make_redis(url: str) -> redis.Redis:
    # decode_responses=True -> we get str instead of bytes back.
    # Short timeouts: if Redis is down we want to fail fast and fall back, not hang requests.
    return redis.Redis.from_url(
        url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2
    )
