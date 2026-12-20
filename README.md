# URL Shortener with Analytics

Submit a long URL, get a short one (`http://localhost:8000/100000`). Every click is counted
(time, referrer, device) and shown on a dashboard.

Stack: **FastAPI** · **SQLAlchemy** (SQLite for dev, PostgreSQL in Docker) · **Redis** (cache, rate limit, ID blocks, click queue) · **nginx** · **Docker Compose** · **pytest** · **Locust**

## Quick start (Docker - the full production-like stack)

```bash
docker compose up --build
# open http://localhost:8000/dashboard      API docs: http://localhost:8000/docs
curl -X POST localhost:8000/api/shorten -H 'content-type: application/json' \
     -d '{"url":"https://www.python.org/downloads/"}'
curl -i localhost:8000/100000                # -> 302 Found, Location: https://www.python.org/downloads/
```
This starts: Postgres, Redis, a one-shot `init` job, **two** app servers, the click `worker`, and nginx as load balancer.

## Quick start (no Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
# needs a Redis on localhost:6379  (docker run -p 6379:6379 redis:7-alpine)
cp .env.example .env
uvicorn app.main:app --reload          # terminal 1: API + dashboard
python -m app.worker                   # terminal 2: click logging worker
```

## Tests and load test

```bash
pytest                                 # 41 tests, no Redis/Postgres needed (fakeredis + in-memory SQLite)
CREATE_RATE_LIMIT=100000 REDIRECT_RATE_LIMIT=1000000 docker compose up --build
locust -f loadtest/locustfile.py --host http://localhost:8000   # open http://localhost:8089
```

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/shorten` | `{url, custom_alias?, expires_in_days?}` -> 201 link |
| GET | `/{code}` | 302 redirect (404 unknown/expired) |
| GET | `/api/links?limit&offset` | list active links with click totals |
| GET | `/api/links/{code}/stats?days=30` | clicks per day, top referrers, devices |
| GET | `/api/stats/summary` | totals, top links, devices |
| DELETE | `/api/links/{code}` | deactivate a link |
| GET | `/dashboard` · `/health` · `/docs` | UI · health check · Swagger UI |

## Folder structure

```
url-shortener/
├── app/
│   ├── main.py            app factory, wires everything
│   ├── config.py          settings from environment
│   ├── database.py        engine, session factory, Base
│   ├── models.py          tables: links, clicks
│   ├── schemas.py         request/response validation
│   ├── base62.py          number <-> short string
│   ├── id_generator.py    collision-free IDs across servers
│   ├── cache.py           Redis cache-aside for links
│   ├── rate_limiter.py    per-IP fixed-window limiter
│   ├── click_queue.py     producer: push click events
│   ├── worker.py          consumer: queue -> database
│   ├── user_agent.py      device / referrer parsing
│   ├── services.py        business logic + analytics queries
│   ├── deps.py            FastAPI dependencies (DB session, rate limit)
│   ├── bootstrap.py       create tables + seed ID counter
│   ├── init_db.py         one-shot setup job
│   ├── routers/api.py     /api/* endpoints
│   ├── routers/redirect.py GET /{code}
│   └── static/dashboard.html
├── tests/                 pytest suite
├── loadtest/locustfile.py
├── nginx/nginx.conf
├── docs/                  01 why/how · 02 flowcharts · 03 line-by-line deep dive
├── Dockerfile · docker-compose.yml
└── requirements.txt · requirements-dev.txt · .env.example
```

Read the docs in order: `docs/01_PROJECT_EXPLAINED.md`, `docs/02_FLOWCHARTS.md`, `docs/03_CODE_DEEP_DIVE.md`.

## Production notes (honest limitations)
- No authentication: anyone can create links and read stats. Add API keys/OAuth before exposing publicly.
- Schema is created with `create_all`; use Alembic migrations for real schema changes.
- Click queue is a Redis list (at-most-once if the worker dies mid-batch). Redis Streams or Kafka give at-least-once.
- `clicks` should be range-partitioned by date on PostgreSQL once it reaches hundreds of millions of rows (see docs/01).
