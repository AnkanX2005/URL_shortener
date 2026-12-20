import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database import make_session_factory
from app.main import create_app


@pytest.fixture
def settings():
    return Settings(
        database_url="sqlite://",
        redis_url="redis://unused:6379/0",
        base_url="http://short.test",
        create_rate_limit=5,
        redirect_rate_limit=50,
        id_block_size=10,
    )


@pytest.fixture
def redis_client():
    return fakeredis.FakeRedis(decode_responses=True)


@pytest.fixture
def engine():
    # StaticPool: every connection shares ONE in-memory SQLite database.
    return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


@pytest.fixture
def session_factory(engine):
    return make_session_factory(engine)


@pytest.fixture
def app(settings, redis_client, engine):
    return create_app(settings=settings, redis_client=redis_client, engine=engine)


@pytest.fixture
def client(app):
    with TestClient(app, follow_redirects=False) as c:  # `with` runs startup (creates tables)
        yield c


def make_link(client, url="https://example.com/some/long/path", **extra):
    res = client.post("/api/shorten", json={"url": url, **extra})
    assert res.status_code == 201, res.text
    return res.json()
