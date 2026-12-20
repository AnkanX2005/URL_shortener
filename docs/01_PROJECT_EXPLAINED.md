# 01 - What this project is, why it exists, and how it works

## 1. The problem

Long links such as `https://shop.example.com/products/shoes?utm_source=newsletter&utm_campaign=spring&ref=abc123`
are ugly, break in SMS/tweets/print, and tell the owner nothing about who clicked. A URL shortener solves two things:

1. **Convenience** - `http://short.test/100000` is easy to share, type, or put in a QR code.
2. **Analytics** - because every visitor passes through *our* server on the way to the real page, we can count
   clicks and record when, from which site (referrer) and on which kind of device.

## 2. Requirements (Dev cycle 1)

Functional
- F1 Create a short link from a long URL (optionally with a custom alias and an expiry).
- F2 Visiting the short link redirects to the long URL.
- F3 Record every click (timestamp, referrer, device) without slowing the redirect.
- F4 A dashboard shows totals, clicks per day, top referrers, device split, top links.
- F5 Links can be deactivated.

Non-functional
- N1 **Read-heavy**: redirects outnumber creations roughly 100:1 -> the redirect path must be very fast.
- N2 **Horizontally scalable**: many identical app servers behind a load balancer; no two may generate the same code.
- N3 **Resilient**: if Redis is down, redirects must still work (from the database).
- N4 **Abuse-resistant**: rate-limit by client IP; validate URLs; stop redirect loops.
- N5 **Testable and deployable**: automated tests, Docker, load test.

## 3. API design

| Endpoint | Request | Response |
|---|---|---|
| `POST /api/shorten` | `{"url": "...", "custom_alias": "spring-sale", "expires_in_days": 30}` | `201 {code, short_url, long_url, created_at, expires_at, total_clicks}` · `409` alias taken · `422` invalid input · `429` rate limited |
| `GET /{code}` | - | `302` + `Location` header · `404` not found/expired |
| `GET /api/links` | `?limit=20&offset=0` | `{items:[...], limit, offset}` |
| `GET /api/links/{code}/stats` | `?days=30` | `{total_clicks, clicks_by_day[], top_referrers[], devices[]}` |
| `GET /api/stats/summary` | `?days=30` | `{total_links, total_clicks, clicks_by_day[], top_links[], devices[]}` |
| `DELETE /api/links/{code}` | - | `204` |

Design choices: the **short link lives at the root** (`/{code}`) to keep URLs short, so everything else (`/api`, `/dashboard`,
`/health`, `/docs`) is *reserved* and cannot be used as an alias. The JSON API is namespaced under `/api`.

## 4. Database schema

```
links                                   clicks
-----                                   ------
id          BIGINT  PK (from allocator) id         BIGINT  PK auto
code        VARCHAR(32) UNIQUE, indexed link_id    BIGINT  FK -> links.id
long_url    TEXT                        clicked_at TIMESTAMPTZ  indexed
created_at  TIMESTAMPTZ                 referrer   VARCHAR(255)  host only, "direct" if none
expires_at  TIMESTAMPTZ NULL            device     VARCHAR(16)   mobile/tablet/desktop/bot/unknown
is_active   BOOLEAN                     INDEX (link_id, clicked_at)
```

Why two tables? `links` is small and read constantly (and cached). `clicks` is huge, append-only, and only read in
aggregate. Keeping them apart lets each be optimised and scaled separately.
Why store only the referrer *host*? Grouping by `news.site` is useful; grouping by every unique article URL is not (and is more private).

## 5. How a short code is made

1. Get a **unique integer ID** (section 7 explains how uniqueness is guaranteed across servers).
2. **Base62-encode** it: digits `0-9`, `A-Z`, `a-z` = 62 symbols, so `ID = 916132832` becomes `100000`.
3. The code is *derived from* the ID, so it is unique by construction - no "generate random, check, retry" loop.

Capacity: 6 characters hold 62^6 = 56.8 billion links; 7 characters hold 3.5 trillion. We start the counter at 62^5 so every
generated code has at least 6 characters.
Trade-off: sequential IDs make codes *guessable/enumerable* (`100000`, `100001`...). If links must be unguessable, shuffle the ID
(e.g. multiply by a large odd number modulo 62^7, or XOR with a secret) before encoding. Custom aliases are supported too.

## 6. The three pipelines

**Create:** client -> nginx -> app -> validate (Pydantic) -> rate-limit (Redis) -> allocate ID -> base62 -> INSERT into `links` ->
clear any "not found" marker in cache -> return JSON.

**Redirect (the hot path):** client -> nginx -> app -> rate-limit -> cache lookup in Redis -> (miss: SELECT from DB, fill cache)
-> push click event on Redis queue -> answer `302 Location: long_url`. A cache hit performs **zero** database work.

**Analytics:** the **worker** (separate process) blocks on the Redis queue, grabs up to 500 events, parses referrer/device, and
inserts them in **one** transaction. The dashboard calls `/api/...stats` which runs `GROUP BY` queries on `clicks`.

Why a queue? Writing a DB row inside every redirect would make the redirect as slow as the database and make a DB outage break
redirects. Pushing to Redis is microseconds; the worker batches inserts (one transaction for 500 rows is far cheaper than 500).

## 7. Scalability - every point from the brief, and how it is implemented

| Brief | Implementation here |
|---|---|
| Read-heavy: cache hot links, read replicas | Redis cache-aside (`cache.py`, TTL 1 h). Read replicas: point stats queries at a replica by giving `services.link_stats/summary_stats` a second session factory (not enabled by default because it needs a real replica). |
| Multiple servers must not collide on codes | **Range allocation** (`id_generator.py`): each instance reserves 1000 IDs with one atomic Redis `INCRBY`, then serves them from memory. An alternative is Snowflake IDs (timestamp + machine id + sequence) which need no Redis at all but are longer (64-bit => 11 base62 chars). |
| Click logs grow fast: queue + partition by date | Queue: Redis list + worker (`click_queue.py`, `worker.py`). Partitioning: see 8. |
| Stateless app servers behind a load balancer | App servers hold no user state (everything is in Redis/Postgres). `docker-compose.yml` runs `app1` and `app2` behind nginx. |

## 8. Partitioning `clicks` by date (PostgreSQL)

```sql
CREATE TABLE clicks (
  id BIGSERIAL, link_id BIGINT NOT NULL, clicked_at TIMESTAMPTZ NOT NULL,
  referrer VARCHAR(255), device VARCHAR(16),
  PRIMARY KEY (id, clicked_at)
) PARTITION BY RANGE (clicked_at);

CREATE TABLE clicks_2026_12 PARTITION OF clicks FOR VALUES FROM ('2026-12-01') TO ('2027-01-01');
CREATE INDEX ON clicks (link_id, clicked_at);
```
Benefits: queries for "last 30 days" touch only 1-2 partitions; old months can be detached/archived instantly with
`DROP TABLE clicks_2026_01` instead of a slow `DELETE`. A scheduled job creates next month's partition. (Not enabled by default
so the project runs on SQLite too; the application code does not change.)

## 9. 301 vs 302 - the interview trade-off

| | 301 Moved Permanently | 302 Found (temporary) |
|---|---|---|
| Browser behaviour | **Caches** the redirect; next visit goes straight to the target without contacting us | Asks us every time |
| Click counting | **Undercounts** - repeat visits by the same browser never reach the server | Accurate |
| Server load | Lower | Higher (every click hits us) |
| SEO | Passes link equity to the target (good for permanent links) | Search engines may keep indexing the short URL |
| Can you change/disable the link later? | Hard - browsers may remember the old target for a long time | Easy |

We default to **302** because analytics and the ability to deactivate links are the product. Set `REDIRECT_STATUS=301` when
you want the offloaded traffic and don't need accurate counts. (307/308 are the method-preserving variants; irrelevant for GET.)

## 10. Failure behaviour (what happens when X dies?)

| Failure | Effect |
|---|---|
| Redis down | Cache, rate limiter and queue **fail open**: redirects still work via DB, rate limiting is skipped, those clicks are not logged. Creating links fails because ID allocation needs Redis (a 500). |
| Database down | Cached links keep redirecting; uncached ones and `/api` fail. Queue keeps filling; the worker returns events to the queue and retries. |
| Worker down | Redirects unaffected; events pile up in Redis and are processed when it returns. |
| App server dies | nginx sends traffic to the other one. |
| Worker crashes mid-batch | Up to one batch (500 clicks) lost (at-most-once). Fix: Redis Streams with consumer groups + ack. |
| Redis loses data | `bootstrap.seed_id_counter` raises the counter above the highest ID in the DB so codes are never reused. Compose enables Redis AOF persistence. |

## 11. Security notes
- Only `http/https` URLs accepted (blocks `javascript:` and `file:` links). 2048-character limit.
- Cannot shorten a URL pointing at the service itself (redirect loop).
- Rate limits per IP; `X-Forwarded-For` is trusted only when `TRUST_PROXY_HEADERS=true` (otherwise a client could spoof its IP).
- Dashboard writes data with `textContent`, never `innerHTML`, so a malicious URL or referrer cannot inject script (XSS).
- Missing for production: authentication, per-user ownership of links, malware/phishing URL checking.

## 12. Interview questions you should now be able to answer
1. *Why base62 and not a hash of the URL?* Hashes collide and need collision handling; encoding a unique ID cannot collide, and the length is predictable.
2. *How do two servers avoid the same code?* Each reserves a block of IDs from an atomic Redis counter.
3. *Why not an auto-increment DB column?* It would work for one DB but makes the DB a bottleneck on every create and complicates sharding; here IDs are issued in memory.
4. *Why 302?* Accurate counts + revocable. 301 is cacheable by browsers.
5. *Why cache negative results?* A scanner hitting random codes would otherwise hammer the DB.
6. *What if a cached link is deleted?* `deactivate_link` deletes the cache key; TTL is the safety net.
7. *Why a queue for clicks?* Keeps the redirect fast and independent of DB health; enables batching.
8. *How would you scale reads further?* More cache, CDN/edge redirects, read replicas, shard `links` by code.
9. *How do you prevent abuse?* Rate limiting, URL validation, auth, and blocklists.
10. *Cache stampede?* When a hot key expires many requests hit the DB at once; mitigate with jittered TTLs, request coalescing, or locking (not implemented).
