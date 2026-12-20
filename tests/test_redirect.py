import json
from datetime import timedelta

from app.models import Link, utcnow
from tests.conftest import make_link


def test_redirect_is_302_by_default(client):
    code = make_link(client, url="https://example.com/target")["code"]
    res = client.get(f"/{code}")
    assert res.status_code == 302
    assert res.headers["location"] == "https://example.com/target"


def test_301_when_configured(settings, redis_client, engine):
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings.redirect_status = 301
    with TestClient(create_app(settings, redis_client, engine), follow_redirects=False) as c:
        code = make_link(c)["code"]
        assert c.get(f"/{code}").status_code == 301


def test_unknown_code_404_and_negative_cached(client, redis_client):
    assert client.get("/zzzzzz").status_code == 404
    assert redis_client.get("url:zzzzzz") == "__none__"


def test_created_alias_overrides_negative_cache(client):
    assert client.get("/promo-1").status_code == 404
    make_link(client, custom_alias="promo-1")
    assert client.get("/promo-1").status_code == 302


def test_second_request_served_from_cache(client, redis_client, session_factory):
    code = make_link(client)["code"]
    assert redis_client.get(f"url:{code}") is None  # not cached until first read
    client.get(f"/{code}")
    assert json.loads(redis_client.get(f"url:{code}"))["long_url"].startswith("https://example.com")
    # remove the row; a cache hit must still redirect
    with session_factory() as db:
        db.query(Link).delete()
        db.commit()
    assert client.get(f"/{code}").status_code == 302


def test_expired_link_is_404(client, session_factory):
    code = make_link(client, expires_in_days=1)["code"]
    with session_factory() as db:
        link = db.query(Link).filter_by(code=code).one()
        link.expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    assert client.get(f"/{code}").status_code == 404


def test_cache_works_without_redis(client, app):
    """Fail-open: if Redis errors, redirects still work via the database."""
    import redis

    code = make_link(client)["code"]

    class Broken:
        def __getattr__(self, name):
            def boom(*a, **k):
                raise redis.ConnectionError("down")
            return boom

    app.state.cache._redis = Broken()
    app.state.redis = Broken()
    app.state.rate_limiter._redis = Broken()
    assert client.get(f"/{code}").status_code == 302


def test_get_enqueues_click_but_head_does_not(client, redis_client):
    code = make_link(client)["code"]
    client.head(f"/{code}")
    assert redis_client.llen("clicks:queue") == 0
    client.get(f"/{code}", headers={"referer": "https://news.site/post", "user-agent": "iPhone Mobile"})
    assert redis_client.llen("clicks:queue") == 1
    event = json.loads(redis_client.lrange("clicks:queue", 0, -1)[0])
    assert event["referrer"] == "https://news.site/post"


def test_rate_limit_on_create(client):
    for i in range(5):
        assert client.post("/api/shorten", json={"url": f"https://example.com/{i}"}).status_code == 201
    res = client.post("/api/shorten", json={"url": "https://example.com/over"})
    assert res.status_code == 429 and "retry-after" in res.headers
