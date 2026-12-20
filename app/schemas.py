"""Request/response shapes. Pydantic validates incoming JSON and serialises outgoing JSON."""
import re
from datetime import datetime

from pydantic import BaseModel, Field, HttpUrl, field_validator

MAX_URL_LENGTH = 2048
ALIAS_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
# Paths the app itself uses; a link code must never shadow them.
RESERVED = {"api", "dashboard", "health", "docs", "redoc", "openapi.json", "static", "favicon.ico"}


class ShortenRequest(BaseModel):
    url: HttpUrl
    custom_alias: str | None = None
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)

    @field_validator("url")
    @classmethod
    def url_not_too_long(cls, v: HttpUrl) -> HttpUrl:
        if len(str(v)) > MAX_URL_LENGTH:
            raise ValueError(f"url must be at most {MAX_URL_LENGTH} characters")
        return v

    @field_validator("custom_alias")
    @classmethod
    def alias_is_valid(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not ALIAS_RE.match(v):
            raise ValueError("alias must be 3-32 characters: letters, digits, - or _")
        if v.lower() in RESERVED:
            raise ValueError("this alias is reserved")
        return v


class LinkOut(BaseModel):
    code: str
    short_url: str
    long_url: str
    created_at: datetime
    expires_at: datetime | None = None
    total_clicks: int = 0


class LinkList(BaseModel):
    items: list[LinkOut]
    limit: int
    offset: int


class DayCount(BaseModel):
    day: str
    clicks: int


class LabelCount(BaseModel):
    label: str
    clicks: int


class LinkStats(BaseModel):
    code: str
    long_url: str
    total_clicks: int
    clicks_by_day: list[DayCount]
    top_referrers: list[LabelCount]
    devices: list[LabelCount]


class TopLink(BaseModel):
    code: str
    long_url: str
    clicks: int


class Summary(BaseModel):
    total_links: int
    total_clicks: int
    clicks_by_day: list[DayCount]
    top_links: list[TopLink]
    devices: list[LabelCount]
