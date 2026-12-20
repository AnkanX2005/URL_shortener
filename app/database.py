"""Database plumbing: engine, session factory and the declarative Base."""
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """All ORM models inherit from this so SQLAlchemy can find their tables."""


def make_engine(database_url: str) -> Engine:
    kwargs: dict = {"pool_pre_ping": True}  # test a connection before use; survives DB restarts
    if database_url.startswith("sqlite"):
        # FastAPI runs sync endpoints in a thread pool; SQLite must allow that.
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(database_url, **kwargs)


def make_session_factory(engine: Engine) -> "sessionmaker[Session]":
    # expire_on_commit=False: objects stay readable after commit without a re-query.
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
