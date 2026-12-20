"""The hot path: GET /{code} -> HTTP redirect. Must stay as cheap as possible."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app import services
from app.click_queue import enqueue_click
from app.deps import get_db, redirect_rate_limit
from app.schemas import CODE_RE

router = APIRouter()


# HEAD is accepted (link-preview bots use it) but only GET counts as a click.
@router.api_route("/{code}", methods=["GET", "HEAD"], include_in_schema=False)
def follow(
    code: str,
    request: Request,
    db: Session = Depends(get_db),
    _rate: None = Depends(redirect_rate_limit),
):
    state = request.app.state
    if not CODE_RE.match(code):
        raise HTTPException(404, "Link not found")

    link = services.resolve_link(db, state.cache, code)  # Redis -> DB fallback
    if link is None:
        raise HTTPException(404, "Link not found or expired")

    if request.method == "GET":
        enqueue_click(
            state.redis,
            state.settings.click_queue_key,
            link.id,
            request.headers.get("referer"),
            request.headers.get("user-agent"),
        )

    headers = {"Cache-Control": "no-store"} if state.settings.redirect_status != 301 else {}
    return RedirectResponse(link.long_url, status_code=state.settings.redirect_status, headers=headers)
