"""Tiny helpers that turn raw HTTP headers into analytics-friendly labels."""
from urllib.parse import urlparse

_BOT_HINTS = ("bot", "spider", "crawl", "slurp", "preview", "facebookexternalhit", "curl", "wget")
_TABLET_HINTS = ("ipad", "tablet")
_MOBILE_HINTS = ("mobi", "iphone", "android")


def parse_device(user_agent: str | None) -> str:
    """Returns one of: bot, tablet, mobile, desktop, unknown."""
    if not user_agent:
        return "unknown"
    ua = user_agent.lower()
    if any(h in ua for h in _BOT_HINTS):
        return "bot"
    if any(h in ua for h in _TABLET_HINTS):
        return "tablet"
    if any(h in ua for h in _MOBILE_HINTS):  # checked after tablet: Android tablets lack "mobi"
        return "mobile"
    return "desktop"


def parse_referrer_host(referrer: str | None) -> str:
    """'https://news.site/a/b?x=1' -> 'news.site'; missing/garbage -> 'direct'."""
    if not referrer:
        return "direct"
    host = urlparse(referrer).hostname
    return host[:255] if host else "direct"
