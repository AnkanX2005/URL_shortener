"""Business logic. Routers call these; these call the DB, cache and ID allocator."""
import logging
from datetime import timedelta

from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import base62
from app.cache import CachedLink, LinkCache
from app.id_generator import IdAllocator
from app.models import Click, Link, as_utc, utcnow

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 5


class AliasTakenError(Exception):
    """The requested custom alias already belongs to another link."""


class CodeGenerationError(Exception):
    """Could not find a free code after several attempts (should be practically impossible)."""


# --------------------------------------------------------------------------- create
def create_link(
    db: Session,
    allocator: IdAllocator,
    cache: LinkCache,
    long_url: str,
    custom_alias: str | None = None,
    expires_in_days: int | None = None,
) -> Link:
    expires_at = utcnow() + timedelta(days=expires_in_days) if expires_in_days else None
    for _ in range(MAX_ATTEMPTS):
        link_id = allocator.next_id()
        code = custom_alias or base62.encode(link_id)
        link = Link(id=link_id, code=code, long_url=long_url, expires_at=expires_at)
        db.add(link)
        try:
            db.commit()
        except IntegrityError:  # unique(code) violated
            db.rollback()
            if custom_alias:
                raise AliasTakenError(custom_alias)
            continue  # a generated code collided with someone's custom alias: take the next ID
        cache.delete(code)  # clear any "does not exist" marker left from an earlier miss
        return link
    raise CodeGenerationError("could not allocate a unique code")


# --------------------------------------------------------------------------- resolve
def resolve_link(db: Session, cache: LinkCache, code: str) -> CachedLink | None:
    """Cache-aside lookup: Redis first, database second, then populate Redis."""
    hit, cached = cache.get(code)
    if hit:
        return cached  # may be None for a negative hit

    link = db.scalar(select(Link).where(Link.code == code))
    expired = link is not None and link.expires_at is not None and as_utc(link.expires_at) <= utcnow()
    if link is None or not link.is_active or expired:
        cache.set_negative(code)
        return None

    expires = as_utc(link.expires_at) if link.expires_at else None
    cache.set(code, link.id, link.long_url, expires)
    return CachedLink(id=link.id, long_url=link.long_url)


def deactivate_link(db: Session, cache: LinkCache, code: str) -> bool:
    link = db.scalar(select(Link).where(Link.code == code, Link.is_active.is_(True)))
    if link is None:
        return False
    link.is_active = False
    db.commit()
    cache.delete(code)  # otherwise the cached copy would keep redirecting
    return True


# --------------------------------------------------------------------------- analytics
def _fill_days(rows: list[tuple], days: int) -> list[dict]:
    """Turn sparse (day, count) rows into one entry per day, zeros included."""
    counts = {str(day): n for day, n in rows}
    today = utcnow().date()
    series = []
    for offset in range(days - 1, -1, -1):
        day = str(today - timedelta(days=offset))
        series.append({"day": day, "clicks": counts.get(day, 0)})
    return series


def _since(days: int):
    return (utcnow() - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)


def link_stats(db: Session, link: Link, days: int = 30) -> dict:
    total = db.scalar(select(func.count(Click.id)).where(Click.link_id == link.id)) or 0
    day = func.date(Click.clicked_at)
    by_day = db.execute(
        select(day, func.count(Click.id))
        .where(Click.link_id == link.id, Click.clicked_at >= _since(days))
        .group_by(day)
    ).all()

    def grouped(column):
        n = func.count(Click.id)
        rows = db.execute(
            select(column, n).where(Click.link_id == link.id).group_by(column).order_by(desc(n)).limit(5)
        ).all()
        return [{"label": label, "clicks": c} for label, c in rows]

    return {
        "code": link.code,
        "long_url": link.long_url,
        "total_clicks": total,
        "clicks_by_day": _fill_days([tuple(r) for r in by_day], days),
        "top_referrers": grouped(Click.referrer),
        "devices": grouped(Click.device),
    }


def summary_stats(db: Session, days: int = 30) -> dict:
    day = func.date(Click.clicked_at)
    n = func.count(Click.id)
    by_day = db.execute(select(day, n).where(Click.clicked_at >= _since(days)).group_by(day)).all()
    top = db.execute(
        select(Link.code, Link.long_url, n.label("c"))
        .join(Click, Click.link_id == Link.id)
        .group_by(Link.id, Link.code, Link.long_url)
        .order_by(desc("c"))
        .limit(5)
    ).all()
    devices = db.execute(select(Click.device, n).group_by(Click.device).order_by(desc(n))).all()
    return {
        "total_links": db.scalar(select(func.count(Link.id)).where(Link.is_active.is_(True))) or 0,
        "total_clicks": db.scalar(select(func.count(Click.id))) or 0,
        "clicks_by_day": _fill_days([tuple(r) for r in by_day], days),
        "top_links": [{"code": c, "long_url": u, "clicks": k} for c, u, k in top],
        "devices": [{"label": d, "clicks": k} for d, k in devices],
    }
