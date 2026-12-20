import pytest

from app.user_agent import parse_device, parse_referrer_host


@pytest.mark.parametrize(
    "ua,expected",
    [
        (None, "unknown"),
        ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) Mobile/15E148", "mobile"),
        ("Mozilla/5.0 (iPad; CPU OS 17_0)", "tablet"),
        ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120", "desktop"),
        ("Googlebot/2.1 (+http://www.google.com/bot.html)", "bot"),
    ],
)
def test_device(ua, expected):
    assert parse_device(ua) == expected


def test_referrer():
    assert parse_referrer_host("https://news.site/a/b?x=1") == "news.site"
    assert parse_referrer_host(None) == "direct"
    assert parse_referrer_host("not a url") == "direct"
