# 03 - Deep dive: every module, function, import and library

Goal: after reading this, a complete beginner can answer any question about the project.
Part A = concepts you need. Part B = libraries. Part C = request-by-request data flow.
Part D = every file, in dependency order. Part E = tests, Docker, load test. Part F = FAQ.

---------------------------------------------------------------------------
## PART A - Concepts

**HTTP request/response.** A browser sends `GET /abc123` plus *headers* (extra info such as `Referer` = the page the user came
from, `User-Agent` = browser/device description). The server answers with a *status code* and headers.

**Redirect.** A response with status `301`/`302` and a `Location: https://...` header tells the browser "go there instead".
That single mechanism is the entire product.

**API / endpoint / route.** A URL + method the server understands (`POST /api/shorten`). A *router* groups related routes.

**JSON.** Text format for structured data: `{"url": "https://a.com"}`. Requests and responses of `/api` use it.

**Database / table / row / index / transaction.** A database stores rows in tables. An *index* is a sorted lookup structure that makes
`WHERE code = 'abc'` fast instead of scanning every row. A *transaction* groups changes so they all succeed or all fail (`commit`/`rollback`).

**ORM (SQLAlchemy).** Lets us write Python classes (`Link`) instead of SQL strings; it translates between them.

**Cache (Redis) and cache-aside.** Redis is an in-memory key-value store: reads take microseconds, versus milliseconds for a database.
Cache-aside: look in the cache; on a miss read the database and *store the answer in the cache* for next time. TTL (time to live) =
automatic expiry so stale data eventually disappears.

**Queue.** A list where producers add items at one end and a consumer removes them from the other (FIFO). It decouples "something
happened" from "process it", so the fast path never waits for the slow one.

**Rate limiting (fixed window).** Count requests per client per time window (e.g. 20 per 60 s). Window id = `now // 60`. Counter key
`rl:create:<ip>:<window_id>` is incremented; above the limit -> HTTP 429.

**Dependency injection.** FastAPI looks at an endpoint's parameters; for `db: Session = Depends(get_db)` it *calls `get_db` for you*
and passes the result in. Benefit: endpoints stay small, and shared setup/cleanup (open/close a DB session, check rate limit) lives in one place.

**Stateless server.** The process keeps nothing that must survive a restart or that other servers need. Shared data lives in Redis/Postgres,
so any server can serve any request and you can add/remove servers freely.

**Fail-open.** If a helper (cache, limiter) breaks, skip it and keep serving instead of erroring. Availability over strictness.

**Idempotent / atomic.** Atomic = indivisible; Redis `INCR`/`INCRBY` are atomic, so two servers calling at once get different numbers.

---------------------------------------------------------------------------
## PART B - Libraries and what each does

| Library | What it is | What we use it for | Depends on |
|---|---|---|---|
| **FastAPI** | Web framework | Defines routes, parses/validates input, dependency injection, auto-generated docs at `/docs` | Starlette (HTTP/routing core), Pydantic (validation) |
| **Starlette** | ASGI toolkit under FastAPI | `RedirectResponse`, `FileResponse`, `TestClient` | anyio |
| **Uvicorn** | ASGI server | The process that listens on a port and feeds requests to FastAPI. `uvicorn[standard]` adds speedups (uvloop, httptools) | h11 / httptools |
| **Pydantic** (v2) | Data validation | `BaseModel` classes: reject bad input with 422, shape JSON output; `HttpUrl` validates URLs | pydantic-core (Rust) |
| **pydantic-settings** | Settings from env | `Settings(BaseSettings)` reads `DATABASE_URL` etc. from environment or `.env` | Pydantic |
| **SQLAlchemy 2.0** | ORM + SQL toolkit | Engine, sessions, models, `select()` queries, `func.count` | a DB driver |
| **psycopg2-binary** | PostgreSQL driver | Lets SQLAlchemy talk to Postgres (`postgresql+psycopg2://`). SQLite needs no driver (built into Python) | libpq (bundled in "binary") |
| **redis (redis-py)** | Redis client | `get/set/incrby/lpush/brpop/pipeline` | a Redis server |
| **pytest** | Test runner | Finds `test_*.py`, runs functions, `fixture`s provide shared setup | - |
| **httpx** | HTTP client | Required by Starlette's `TestClient` | - |
| **fakeredis** | Fake Redis in memory | Tests run without a Redis server | redis-py |
| **Locust** | Load-testing tool | Simulates thousands of users, reports requests/s and latency | gevent |
| **nginx** (Docker image) | Reverse proxy | Load balancer in front of app1/app2 | - |
| **PostgreSQL / Redis** (Docker images) | Database / in-memory store | Production data stores | - |

Python standard-library modules used: `json` (dict <-> text), `re` (regular expressions), `threading` (locks, events),
`signal` (SIGTERM/SIGINT for graceful stop), `time`, `logging`, `dataclasses`, `datetime`, `urllib.parse` (split URLs), `pathlib` (file paths),
`functools.lru_cache` (memoise), `contextlib.asynccontextmanager`, `collections.abc.Iterator` (type hint).

---------------------------------------------------------------------------
## PART C - End-to-end data flow

### C1. Creating a link
1. Browser (dashboard JS) sends `POST /api/shorten` with JSON.
2. nginx forwards to app1 or app2 (adds `X-Forwarded-For`).
3. FastAPI builds `ShortenRequest` from the JSON -> Pydantic validates (`schemas.py`). Failure -> 422.
4. Dependencies run: `create_rate_limit` (Redis counter) and `get_db` (opens a DB session).
5. `api.shorten` checks the URL does not point to ourselves, calls `services.create_link`.
6. `create_link` asks `IdAllocator.next_id()` for an integer; `base62.encode` turns it into the code; a `Link` row is inserted and committed.
7. `cache.delete(code)` removes any stale "not found" marker. Router builds `LinkOut` (with `short_url`) -> 201 JSON.

### C2. Clicking a link
1. `GET /100000` hits `redirect.follow` (the last router, so reserved paths win first).
2. `redirect_rate_limit` dependency counts the request.
3. `CODE_RE` check; then `services.resolve_link` -> `cache.get`.
   - **hit**: use it. **negative hit**: 404. **miss**: `SELECT` from `links`, then `cache.set` or `cache.set_negative`.
4. For GET, `enqueue_click` does `LPUSH` of a JSON event `{link_id, ts, referrer, user_agent}`.
5. Respond `302` with `Location`. Total work on a cache hit: ~3 Redis commands, zero SQL.

### C3. Turning events into analytics
1. `worker.run` loops: `fetch_batch` blocks on `BRPOP`, then `RPOP`s up to 499 more.
2. `process_batch` -> `parse_event` per message (JSON -> `Click` row with `referrer` host and `device` label).
3. One `db.add_all` + `commit` writes the batch.
4. Dashboard calls `/api/stats/summary` or `/api/links/{code}/stats`; `services` runs `GROUP BY` queries and pads missing days with 0.
5. Browser JS draws the numbers and an SVG bar chart; it refreshes every 10 s.

---------------------------------------------------------------------------
## PART D - File by file

### D1. `app/config.py` - settings
Imports
- `lru_cache` (functools): remembers a function's return value so `Settings()` is built once.
- `BaseSettings`, `SettingsConfigDict` (pydantic-settings): `BaseSettings` is a Pydantic model whose fields are filled from environment variables
  (field `redis_url` <- env `REDIS_URL`, case-insensitive) and type-converted (`"302"` -> int 302). `SettingsConfigDict(env_file=".env", extra="ignore")`
  also reads a `.env` file and ignores unknown variables.

`class Settings` - one field per tunable value with a safe default (see comments in the file). Key ones:
`database_url`, `redis_url`, `base_url` (prefix for returned short links), `redirect_status` (301/302), `cache_ttl_seconds`,
`negative_cache_ttl_seconds`, `id_block_size`, `id_offset` (62**5), `create_rate_limit`/`redirect_rate_limit`/`rate_limit_window_seconds`,
`trust_proxy_headers`, `click_queue_key`, `worker_batch_size`, `worker_poll_timeout`, `auto_create_tables`.

`get_settings()` - returns the single cached `Settings`. *Why exist:* one place to change behaviour without editing code (12-factor config).

### D2. `app/database.py` - DB plumbing
Imports: `create_engine` (builds the connection pool), `Engine` (type), `DeclarativeBase` (base class for models), `Session`, `sessionmaker`.
- `class Base(DeclarativeBase)` - every model inherits it; `Base.metadata` is the registry of all tables, used by `create_all`.
- `make_engine(url)` - an *engine* owns a pool of DB connections. `pool_pre_ping=True` tests a connection before use (survives DB restarts).
  For SQLite adds `check_same_thread=False` because FastAPI runs sync endpoints in different threads.
- `make_session_factory(engine)` - returns a callable producing `Session`s. `autoflush=False` (don't auto-send pending changes before queries),
  `expire_on_commit=False` (objects stay readable after commit).

### D3. `app/models.py` - tables
Imports: `datetime`, `timezone`; column types `BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text` from SQLAlchemy;
`Mapped`, `mapped_column` (typed column declarations); `Base`.
- `utcnow()` - current time with UTC timezone (never store local time).
- `as_utc(dt)` - SQLite returns naive datetimes; this attaches UTC so comparing with aware datetimes doesn't crash.
- `class Link` - columns: `id` (BigInteger PK, `autoincrement=False` because *we* assign it), `code` (unique + indexed: the lookup key of the hot path),
  `long_url` (Text, unlimited), `created_at` (default `utcnow`), `expires_at` (nullable), `is_active` (soft-delete flag; keeps click history).
- `class Click` - `id` auto PK (`BigInteger().with_variant(Integer, "sqlite")` because SQLite only auto-increments plain INTEGER keys), `link_id` FK to `links.id`,
  `clicked_at` (indexed), `referrer` host, `device` label. `Index("ix_clicks_link_time", "link_id", "clicked_at")` is a composite index making
  "clicks for link X in the last 30 days" fast.

### D4. `app/base62.py`
- `ALPHABET` - the 62 symbols; position = digit value. `BASE = 62`. `_INDEX` - reverse lookup dict char -> value.
- `encode(number)` - repeated division: `divmod(number, 62)` gives (rest, digit); collect digits, reverse. Example: 62 -> `10` (1*62 + 0). Rejects negatives; 0 -> `"0"`.
- `decode(text)` - for each char: `number = number*62 + value`. Rejects characters not in the alphabet. (Used by tests; handy for debugging.)
*Why:* short, URL-safe (no `+ / =`), reversible.

### D5. `app/redis_client.py`
Import `redis`. `make_redis(url)` -> `redis.Redis.from_url(...)` with `decode_responses=True` (return `str`, not `bytes`) and 2 s timeouts so a dead Redis fails fast.

### D6. `app/id_generator.py` - unique IDs
Imports: `threading` (Lock), `redis`.
- `COUNTER_KEY = "id:counter"` - the shared Redis number.
- `IdAllocator.__init__(client, block_size, offset)` - stores config; `_next` / `_end` define the block currently owned (start empty).
- `next_id()` - under a `threading.Lock` (web threads share one allocator): if the block is exhausted, `INCRBY id:counter block_size` returns the new total;
  our block is `[total - block_size, total)`. Hand out `_next`, increment, return `offset + value`.
  *Why a lock:* otherwise two threads could take the same number. *Why blocks:* one network call per 1000 IDs instead of one per link.
  Gaps appear if a server restarts (unused IDs are skipped) - harmless.
- `ensure_counter_at_least(floor)` - if Redis was wiped, sets the counter so new IDs cannot repeat IDs already in the DB.

### D7. `app/cache.py`
Imports: `json`, `logging`, `dataclass`, `datetime`, `redis`, `utcnow`.
- `NEGATIVE = "__none__"` - marker value meaning "this code doesn't exist".
- `CachedLink(id, long_url)` - frozen dataclass (immutable record). We cache the `id` too so the click event can name the link without a DB read.
- `LinkCache.__init__(client, ttl, negative_ttl)`.
- `_key(code)` -> `"url:<code>"` (a prefix prevents clashes with other Redis keys).
- `get(code)` -> `(hit, link)`. Redis error -> `(False, None)` (fail-open). Value `__none__` -> `(True, None)`. Otherwise JSON-decode.
- `set(code, id, long_url, expires_at)` - `SET key value EX ttl`. TTL = min(default, seconds until the link expires) so the cache never outlives the link; TTL <= 0 -> skip.
- `set_negative(code)` - caches "doesn't exist" for 60 s (shields the DB from scanners).
- `delete(code)` - used on deactivate and on create.

### D8. `app/rate_limiter.py`
Imports: `logging`, `time`, `redis`.
`RateLimiter.check(bucket, identity, limit)`: window id = `int(time.time()) // window`; key `rl:{bucket}:{ip}:{window}`; a *pipeline* sends `INCR` + `EXPIRE` in one
round trip (pipeline = batch several commands); `count > limit` -> `(False, seconds_until_window_ends)` which becomes the `Retry-After` header.
Weakness (known trade-off): a burst at the end of one window plus the start of the next can briefly allow up to 2x the limit. Sliding-window or token-bucket fixes it.

### D9. `app/user_agent.py`
Import `urlparse`.
- `parse_device(ua)` - lower-cases the User-Agent and checks substrings in a deliberate order: bot -> tablet -> mobile -> desktop (iPad strings can contain "Mobile", so tablet is tested first).
  A real product would use a maintained UA-parsing library; this keeps zero dependencies.
- `parse_referrer_host(referrer)` - `urlparse("https://news.site/a").hostname` -> `news.site`; missing/invalid -> `"direct"`.

### D10. `app/click_queue.py`
`enqueue_click(client, queue_key, link_id, referrer, user_agent)` - builds a dict, `json.dumps`, `LPUSH`. Catches `redis.RedisError` and returns False: *a lost analytics event must never break a redirect*.
It stores the **raw** headers; parsing happens in the worker so the redirect does minimal work.

### D11. `app/schemas.py` - validation
Imports: `re`, `datetime`, Pydantic `BaseModel`, `Field`, `HttpUrl`, `field_validator`.
- Constants: `MAX_URL_LENGTH`, `ALIAS_RE` (3-32 chars `[A-Za-z0-9_-]`), `CODE_RE` (1-32), `RESERVED` (paths the app owns).
- `ShortenRequest` - `url: HttpUrl` (Pydantic verifies scheme/host and only http/https), `custom_alias`, `expires_in_days` (`Field(ge=1, le=3650)` = range check).
  `@field_validator` methods run extra checks (length, alias format, reserved words) and raise `ValueError` -> FastAPI turns that into HTTP 422 with a clear message.
- Output models `LinkOut`, `LinkList`, `DayCount`, `LabelCount`, `LinkStats`, `TopLink`, `Summary` - `response_model=` makes FastAPI serialise/filter responses to exactly these shapes and document them in `/docs`.

### D12. `app/services.py` - business logic
Imports: `logging`, `timedelta`, SQLAlchemy `desc, func, select`, `IntegrityError` (raised on unique violations), `Session`, our `base62`, `CachedLink`, `LinkCache`, `IdAllocator`, models and time helpers.
- `AliasTakenError`, `CodeGenerationError` - custom exceptions so services don't know about HTTP; the router maps them to 409/503.
- `create_link(...)` - computes `expires_at`; loop up to 5 times: take an ID, `code = custom_alias or base62.encode(id)`, add + commit. `IntegrityError` means the code exists:
  custom alias -> raise `AliasTakenError`; generated -> retry with the next ID (extremely rare: only if someone's custom alias equals a future generated code).
  Success -> `cache.delete(code)`.
- `resolve_link(db, cache, code)` - the cache-aside algorithm described in C2. Computes `expired`, treats inactive/expired/missing identically (-> negative cache, return None).
- `deactivate_link` - sets `is_active=False` (soft delete) and removes the cache entry.
- `_fill_days(rows, days)` - SQL only returns days that *had* clicks; this builds a dict `{day: count}` and emits one entry for each of the last N days (0 default) so charts have no gaps.
- `_since(days)` - midnight UTC `days-1` days ago.
- `link_stats(db, link, days)` - total = `COUNT(*)`; per-day = `SELECT date(clicked_at), COUNT(*) ... GROUP BY date`; nested helper `grouped(column)` does top-5 `GROUP BY` for referrer and device ordered by count desc.
- `summary_stats(db, days)` - global totals, per-day series, top links (`JOIN clicks ... GROUP BY link ... ORDER BY count DESC LIMIT 5`), device split.
`func.date(...)` and `func.count(...)` are SQL functions; `select(...).where(...).group_by(...)` builds the query; `db.execute(...).all()` runs it.

### D13. `app/deps.py` - dependencies
Imports: `Iterator`, `HTTPException`, `Request`, `Session`, `Settings`.
- `get_db(request)` - generator dependency: creates a session from `request.app.state.session_factory`, `yield`s it to the endpoint, closes it in `finally` (always, even on errors).
  A session connects lazily, so cache-hit redirects never open a DB connection.
- `client_ip(request, settings)` - uses `X-Forwarded-For` (first entry) only when `trust_proxy_headers`; else the TCP peer address. *Why careful:* otherwise any client could fake the header to dodge limits.
- `limit(bucket, setting_name)` - a **dependency factory**: returns a function that asks `app.state.rate_limiter.check(...)` and raises `HTTPException(429, headers={"Retry-After": ...})`.
- `create_rate_limit`, `redirect_rate_limit` - the two configured instances.

### D14. `app/routers/api.py`
Imports: `urlparse`; FastAPI `APIRouter, Depends, HTTPException, Query, Request, Response`; `func, select`; `Session`; `services`; deps; models; schemas.
- `router = APIRouter(prefix="/api", tags=["api"])` - all paths here start with `/api`; `tags` group them in Swagger.
- `_to_out(link, base_url, clicks)` - ORM object -> `LinkOut`, building `short_url`.
- `_get_active_link(db, code)` - fetch or raise 404.
- `shorten` (POST) - `body: ShortenRequest` (FastAPI parses JSON automatically), self-reference check by comparing hostnames, call service, translate exceptions to 409/503.
- `list_links` (GET) - one query: `links LEFT OUTER JOIN clicks`, `GROUP BY link`, `COUNT(clicks)`, newest first, `limit/offset` pagination (`Query(20, ge=1, le=100)` validates bounds).
- `link_stats`, `summary` - thin wrappers around `services`.
- `delete_link` - 204 No Content on success (must return a body-less `Response`).

### D15. `app/routers/redirect.py`
Imports: FastAPI pieces, `RedirectResponse`, `services`, `enqueue_click`, deps, `CODE_RE`.
- `follow(code, request, db, _rate)` - `@router.api_route("/{code}", methods=["GET","HEAD"], include_in_schema=False)`. `{code}` is a *path parameter*. Steps: validate format -> resolve -> enqueue (GET only) -> redirect.
- `Cache-Control: no-store` on 302 stops intermediaries caching it (which would hide clicks); omitted for 301 where caching is the point.
- Included **last** in `main.py` because `/{code}` matches any single path segment; earlier routes (`/health`, `/dashboard`, `/docs`) must be matched first.

### D16. `app/worker.py` - separate process
Imports: `json, logging, signal, threading, time`, `datetime`, `redis`, `SQLAlchemyError`, `Session`, `sessionmaker`, settings, DB factories, `Click`, `make_redis`, parsers.
- `parse_event(raw)` - JSON -> `Click` (`datetime.fromisoformat` rebuilds the timestamp). Bad data -> log + `None` (a poison message must not block the queue forever).
- `fetch_batch(client, key, max, timeout)` - `BRPOP` (blocking pop: sleeps inside Redis up to `timeout` s, no busy loop) then `RPOP key count` for the rest. LPUSH + RPOP = first in, first out.
- `process_batch(session_factory, raw_items)` - parse all, one `add_all` + `commit`. `with session_factory() as db` closes the session automatically.
- `run(settings, stop)` - endless loop until `stop` (a `threading.Event`) is set. Database error -> `RPUSH` events back so none are lost, sleep 2 s. Redis error -> sleep and retry.
- `if __name__ == "__main__":` block registers `SIGINT`/`SIGTERM` handlers that set the event, so `docker stop` finishes the current batch cleanly.
Run several workers in parallel for more throughput: `BRPOP` hands each event to exactly one of them.

### D17. `app/bootstrap.py` and `app/init_db.py`
- `bootstrap(engine, redis_client, settings)` - `Base.metadata.create_all(engine)` (create missing tables); then, if links exist, `ensure_counter_at_least(max_id - offset + 1)`.
- `init_db.py` - runs `bootstrap` as a one-shot command (`python -m app.init_db`). `if __name__ == "__main__"` means "only when run as a script, not when imported".
  In Docker one `init` job does this so two app servers don't race to create tables.

### D18. `app/main.py` - wiring
Imports: `logging`, `asynccontextmanager`, `Path`, `redis`, `FastAPI`, `FileResponse`, `JSONResponse`, `text` (raw SQL fragment), `Engine`, plus all our modules.
- `create_app(settings=None, redis_client=None, engine=None)` - **application factory**: builds everything from arguments or defaults. Tests pass fakes; production passes nothing.
- `lifespan` - code before `yield` runs at startup (optional bootstrap); after `yield` at shutdown.
- `app.state.*` - a bag of shared objects (settings, redis, session_factory, cache, rate_limiter, allocator). Handlers reach them via `request.app.state`.
- `/health` - runs `SELECT 1` and `PING`; 200 if both fine else 503 (used by load balancers/monitors).
- `/dashboard` - returns the HTML file.
- `include_router(api.router)` then `include_router(redirect.router)` (order matters, see D15).
- Bottom: `app = create_app()` is what `uvicorn app.main:app` imports.

### D19. `app/static/dashboard.html`
Plain HTML + CSS + JavaScript, no framework or CDN.
- `api(path, options)` - wrapper around `fetch`; throws an Error with the server's `detail` message on non-2xx.
- `fillList`, `drawChart` - build DOM nodes / SVG rectangles with `createElement` and **`textContent`** (never `innerHTML`) so untrusted strings can't inject script.
- `showDetail` - fetches per-link stats if a link is selected, else the global summary. `loadLinks` - renders the link list. `refresh` - both in parallel via `Promise.all`; `setInterval(refresh, 10000)` polls every 10 s.
- Create button -> `POST /api/shorten`; on success selects the new link.

---------------------------------------------------------------------------
## PART E - Tests, Docker, load test

### E1. Tests (`pytest`)
`tests/conftest.py` provides **fixtures** (reusable setup injected by parameter name):
`settings` (small limits), `redis_client` (fakeredis), `engine` (in-memory SQLite with `StaticPool` so all connections share one DB), `session_factory`, `app`, `client`
(`TestClient` used in a `with` block so startup runs and tables get created). `make_link()` helper creates a link and asserts 201.
- `test_base62.py` known values, round-trip, invalid input.
- `test_id_generator.py` sequence + offset, 4 threads on 2 allocators produce 800 unique IDs, counter floor.
- `test_user_agent.py` device and referrer parsing (parametrised).
- `test_api.py` create, uniqueness, validation (422), alias conflict (409), reserved aliases, self-reference (400), listing, delete + cache invalidation, `/health`, `/dashboard`.
- `test_redirect.py` 302 vs configured 301, 404 + negative cache, negative-cache cleared by create, cache hit works after deleting DB row, expiry, **Redis outage fail-open**, GET enqueues but HEAD doesn't, rate limit 429 + `Retry-After`.
- `test_worker_and_stats.py` event parsing, FIFO batch fetch, full pipeline: redirect -> queue -> worker -> stats endpoints -> list totals.
Run: `pytest` (41 tests, ~2 s).

### E2. Docker
`Dockerfile`: `python:3.12-slim` base; `COPY requirements.txt` + `pip install` *before* copying code (layer caching); non-root user; `CMD uvicorn ... --proxy-headers`.
`docker-compose.yml` services: `db` (Postgres + healthcheck), `redis` (AOF persistence + healthcheck), `init` (one-shot), `app1`/`app2` (same image; YAML anchors `&app`/`<<: *app` avoid repetition),
`worker`, `nginx`. `depends_on ... condition: service_healthy / service_completed_successfully` enforces start order. `x-app-env: &app-env` shares environment variables.
`nginx/nginx.conf`: `upstream` lists both apps (round-robin); `proxy_set_header` forwards the real client IP; the app trusts it because `TRUST_PROXY_HEADERS=true`.

### E3. Load test
`loadtest/locustfile.py`: class `Visitor(HttpUser)`; `on_start` seeds a pool of links once; `@task(95)` clicks random links (no following redirects), `@task(5)` creates links - mirroring real 95:5 read/write.
`name="/[code]"` groups all codes into one row in the report. Look at: requests/s, median and p95/p99 latency, failure %. Remember to raise the rate limits first.
Expected behaviour: Redis-cached redirects are limited mainly by CPU of the Python workers; add more `app` replicas or uvicorn `--workers` to scale.

---------------------------------------------------------------------------
## PART F - FAQ a novice might ask

- **Why is `Depends(...)` written as a default argument?** It's FastAPI's convention: "this parameter's value comes from calling this function".
- **Why `def` and not `async def` endpoints?** SQLAlchemy and redis-py (sync versions) block; FastAPI runs plain `def` endpoints in a thread pool so they don't freeze the event loop.
- **What is ASGI?** The standard interface between async Python web servers (Uvicorn) and frameworks (FastAPI).
- **What does `Mapped[int | None]` mean?** A type hint: this column's Python type is int or None (nullable).
- **Why type hints like `list[str]` and `int | None`?** Python 3.12 supports them natively; hints document intent and power Pydantic/FastAPI.
- **Why do tests need `with TestClient(...)`?** Only the `with` form runs the app's startup (lifespan) code.
- **Why is the redirect route last?** `/{code}` would otherwise swallow `/health` and `/dashboard`.
- **Why soft-delete?** Hard-deleting a link would orphan or destroy its click history.
- **What if two people shorten the same URL?** They get two different codes; each has its own analytics (by design, so different campaigns stay separate).
- **How do I add a new analytics dimension (e.g. country)?** Add a column to `Click`, parse it in `worker.parse_event`, group by it in `services`, show it in the dashboard.
