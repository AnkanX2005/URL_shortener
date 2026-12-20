import json

from app.models import Click, utcnow
from app.worker import fetch_batch, parse_event, process_batch
from tests.conftest import make_link


def test_parse_event_ok_and_malformed():
    raw = json.dumps({"link_id": 7, "ts": utcnow().isoformat(), "referrer": "https://a.com/x", "user_agent": "Googlebot"})
    click = parse_event(raw)
    assert (click.link_id, click.referrer, click.device) == (7, "a.com", "bot")
    assert parse_event("not json") is None
    assert parse_event(json.dumps({"nope": 1})) is None


def test_fetch_batch_respects_max(redis_client):
    for i in range(5):
        redis_client.lpush("q", str(i))
    assert fetch_batch(redis_client, "q", 3, timeout=1) == ["0", "1", "2"]  # FIFO
    assert fetch_batch(redis_client, "q", 10, timeout=1) == ["3", "4"]
    assert fetch_batch(redis_client, "q", 10, timeout=1) == []


def test_pipeline_end_to_end(client, redis_client, session_factory):
    code = make_link(client)["code"]
    ua_mobile = "Mozilla/5.0 (iPhone) Mobile Safari"
    ua_desktop = "Mozilla/5.0 (Windows NT 10.0) Chrome/120"
    for _ in range(3):
        client.get(f"/{code}", headers={"referer": "https://twitter.com/post/1", "user-agent": ua_mobile})
    client.get(f"/{code}", headers={"user-agent": ua_desktop})
    assert redis_client.llen("clicks:queue") == 4

    items = fetch_batch(redis_client, "clicks:queue", 100, timeout=1)
    assert process_batch(session_factory, items) == 4
    with session_factory() as db:
        assert db.query(Click).count() == 4

    stats = client.get(f"/api/links/{code}/stats").json()
    assert stats["total_clicks"] == 4
    assert stats["top_referrers"][0] == {"label": "twitter.com", "clicks": 3}
    assert {"label": "mobile", "clicks": 3} in stats["devices"]
    assert len(stats["clicks_by_day"]) == 30 and stats["clicks_by_day"][-1]["clicks"] == 4

    summary = client.get("/api/stats/summary").json()
    assert summary["total_clicks"] == 4 and summary["total_links"] == 1
    assert summary["top_links"][0]["code"] == code

    listed = client.get("/api/links").json()["items"][0]
    assert listed["total_clicks"] == 4


def test_stats_404_for_unknown_link(client):
    assert client.get("/api/links/nope123/stats").status_code == 404
