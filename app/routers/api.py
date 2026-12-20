"""JSON API under /api: create links, list links, read analytics."""
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import services
from app.deps import create_rate_limit, get_db
from app.models import Click, Link
from app.schemas import LinkList, LinkOut, LinkStats, ShortenRequest, Summary

router = APIRouter(prefix="/api", tags=["api"])


def _to_out(link: Link, base_url: str, clicks: int = 0) -> LinkOut:
    return LinkOut(
        code=link.code,
        short_url=f"{base_url.rstrip('/')}/{link.code}",
        long_url=link.long_url,
        created_at=link.created_at,
        expires_at=link.expires_at,
        total_clicks=clicks,
    )


def _get_active_link(db: Session, code: str) -> Link:
    link = db.scalar(select(Link).where(Link.code == code, Link.is_active.is_(True)))
    if link is None:
        raise HTTPException(404, "Link not found")
    return link


@router.post("/shorten", response_model=LinkOut, status_code=201)
def shorten(
    body: ShortenRequest,
    request: Request,
    db: Session = Depends(get_db),
    _rate: None = Depends(create_rate_limit),
):
    state = request.app.state
    long_url = str(body.url)
    # Refuse links that point back at ourselves (would create redirect loops).
    if urlparse(long_url).hostname == urlparse(state.settings.base_url).hostname:
        raise HTTPException(400, "Cannot shorten a link that points to this service")
    try:
        link = services.create_link(
            db, state.allocator, state.cache, long_url, body.custom_alias, body.expires_in_days
        )
    except services.AliasTakenError:
        raise HTTPException(409, "That alias is already taken")
    except services.CodeGenerationError:
        raise HTTPException(503, "Could not generate a code, please retry")
    return _to_out(link, state.settings.base_url)


@router.get("/links", response_model=LinkList)
def list_links(
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(Link, func.count(Click.id))
        .outerjoin(Click, Click.link_id == Link.id)
        .where(Link.is_active.is_(True))
        .group_by(Link.id)
        .order_by(Link.created_at.desc(), Link.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    base = request.app.state.settings.base_url
    return LinkList(items=[_to_out(link, base, n) for link, n in rows], limit=limit, offset=offset)


@router.get("/links/{code}/stats", response_model=LinkStats)
def link_stats(code: str, days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db)):
    return services.link_stats(db, _get_active_link(db, code), days)


@router.delete("/links/{code}", status_code=204)
def delete_link(code: str, request: Request, db: Session = Depends(get_db)):
    if not services.deactivate_link(db, request.app.state.cache, code):
        raise HTTPException(404, "Link not found")
    return Response(status_code=204)


@router.get("/stats/summary", response_model=Summary)
def summary(days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db)):
    return services.summary_stats(db, days)
