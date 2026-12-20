from tests.conftest import make_link


def test_create_returns_short_link(client):
    body = make_link(client)
    assert body["code"] == "100000"  # first ID = offset 62**5 -> "100000"
    assert body["short_url"] == "http://short.test/100000"
    assert body["total_clicks"] == 0


def test_codes_are_unique(client):
    codes = {make_link(client, url=f"https://example.com/{i}")["code"] for i in range(4)}
    assert len(codes) == 4


def test_invalid_url_rejected(client):
    assert client.post("/api/shorten", json={"url": "not-a-url"}).status_code == 422
    assert client.post("/api/shorten", json={"url": "ftp://example.com/x"}).status_code == 422


def test_custom_alias_and_conflict(client):
    assert make_link(client, custom_alias="spring-sale")["code"] == "spring-sale"
    dup = client.post("/api/shorten", json={"url": "https://other.com", "custom_alias": "spring-sale"})
    assert dup.status_code == 409


def test_reserved_or_bad_alias_rejected(client):
    for alias in ("api", "dashboard", "ab", "has space"):
        res = client.post("/api/shorten", json={"url": "https://example.com", "custom_alias": alias})
        assert res.status_code == 422, alias


def test_refuses_self_referencing_url(client):
    res = client.post("/api/shorten", json={"url": "http://short.test/abc"})
    assert res.status_code == 400


def test_list_links(client):
    make_link(client, url="https://example.com/1")
    make_link(client, url="https://example.com/2")
    data = client.get("/api/links").json()
    assert len(data["items"]) == 2
    assert data["items"][0]["long_url"] == "https://example.com/2"  # newest first


def test_delete_link(client):
    code = make_link(client)["code"]
    assert client.get(f"/{code}").status_code == 302  # also warms the cache
    assert client.delete(f"/api/links/{code}").status_code == 204
    assert client.get(f"/{code}").status_code == 404  # cache was invalidated
    assert client.delete(f"/api/links/{code}").status_code == 404


def test_health(client):
    assert client.get("/health").json() == {"database": "ok", "redis": "ok"}


def test_dashboard_served(client):
    res = client.get("/dashboard")
    assert res.status_code == 200 and "Link dashboard" in res.text
