# 02 - Flowcharts

These are Mermaid diagrams. They render automatically on GitHub, in VS Code (Markdown Preview Mermaid extension) and at https://mermaid.live.

## 1. System architecture

```mermaid
flowchart LR
    U[Browser / client] --> N[nginx load balancer]
    N --> A1[App server 1<br/>FastAPI]
    N --> A2[App server 2<br/>FastAPI]
    A1 & A2 -->|cache, rate limit,<br/>ID blocks, click queue| R[(Redis)]
    A1 & A2 -->|links, stats queries| P[(PostgreSQL)]
    R -->|click events| W[Worker<br/>app.worker]
    W -->|batch INSERT clicks| P
    D[Dashboard page] -->|/api/...| N
```

## 2. Create a short link  (POST /api/shorten)

```mermaid
flowchart TD
    S([POST /api/shorten]) --> V{Valid body?<br/>http/https URL, alias rules}
    V -- no --> E422[422 Unprocessable]
    V -- yes --> RL{Under rate limit?<br/>Redis counter per IP}
    RL -- no --> E429[429 Too Many Requests]
    RL -- yes --> SELF{URL points at<br/>this service?}
    SELF -- yes --> E400[400 Bad Request]
    SELF -- no --> ID[Get next unique ID<br/>from in-memory block]
    ID --> BLK{Block used up?}
    BLK -- yes --> INC[Redis INCRBY reserves<br/>next 1000 IDs] --> ENC
    BLK -- no --> ENC[code = custom alias<br/>or base62 of ID]
    ENC --> INS[INSERT into links]
    INS --> UQ{Unique code<br/>violated?}
    UQ -- "yes, custom alias" --> E409[409 Alias taken]
    UQ -- "yes, generated" --> ID
    UQ -- no --> CLR[Delete stale 'not found'<br/>marker in cache]
    CLR --> OK([201 + short_url])
```

## 3. Follow a short link  (GET /{code}) - the hot path

```mermaid
flowchart TD
    S([GET /abc123]) --> RL{Under rate limit?}
    RL -- no --> E429[429]
    RL -- yes --> FMT{Code format valid?}
    FMT -- no --> E404a[404]
    FMT -- yes --> C{Redis lookup}
    C -- "hit: link" --> Q
    C -- "hit: __none__" --> E404b[404]
    C -- miss --> DB[SELECT from links]
    DB --> F{Found, active,<br/>not expired?}
    F -- no --> NEG[Cache '__none__' for 60 s] --> E404c[404]
    F -- yes --> SET[Cache link, TTL 1 h<br/>or until expiry] --> Q
    Q{Method is GET?} -- yes --> PUSH[LPUSH click event<br/>to Redis queue]
    Q -- "HEAD" --> RESP
    PUSH --> RESP[[302 Found<br/>Location: long_url]]
```
Note: if Redis raises an error at any step, the code logs a warning and carries on (fail-open).

## 4. Click pipeline (asynchronous)

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as App server
    participant R as Redis list clicks:queue
    participant W as Worker
    participant D as PostgreSQL
    B->>A: GET /abc123 (Referer, User-Agent)
    A->>R: LPUSH {link_id, ts, referrer, user_agent}
    A-->>B: 302 Location: long_url
    Note over A,B: request finished, DB never touched on cache hit
    loop forever
        W->>R: BRPOP (wait up to 1 s)
        R-->>W: oldest event
        W->>R: RPOP up to 499 more
        W->>W: parse_referrer_host(), parse_device()
        W->>D: INSERT all rows in ONE transaction
        alt database error
            W->>R: RPUSH events back, sleep 2 s
        end
    end
```

## 5. Dashboard read path

```mermaid
flowchart LR
    DASH[dashboard.html JS] -->|GET /api/links| L[list_links<br/>links LEFT JOIN clicks, GROUP BY]
    DASH -->|GET /api/stats/summary| S[summary_stats]
    DASH -->|GET /api/links/code/stats| K[link_stats]
    S & K --> G[GROUP BY date / referrer / device<br/>on clicks]
    G --> FILL[_fill_days: add zero-click days]
    FILL --> JSON[JSON] --> DASH
    DASH --> SVG[draw bar chart with SVG]
```

## 6. Collision-free ID allocation across servers

```mermaid
flowchart LR
    R[(Redis counter id:counter)]
    A1[App 1<br/>block 0 to 999] -. "INCRBY 1000 -> 1000" .-> R
    A2[App 2<br/>block 1000 to 1999] -. "INCRBY 1000 -> 2000" .-> R
    A1 --> I1["IDs 0,1,2,... served from memory"]
    A2 --> I2["IDs 1000,1001,... served from memory"]
    I1 & I2 --> B62["+ offset 62^5, then base62 encode"]
```

## 7. Data model

```mermaid
erDiagram
    LINKS ||--o{ CLICKS : "receives"
    LINKS {
        bigint id PK
        varchar code UK
        text long_url
        timestamptz created_at
        timestamptz expires_at
        boolean is_active
    }
    CLICKS {
        bigint id PK
        bigint link_id FK
        timestamptz clicked_at
        varchar referrer
        varchar device
    }
```

## 8. Docker deployment topology

```mermaid
flowchart TD
    DB[(db: postgres)] --> INIT[init: python -m app.init_db<br/>runs once]
    RD[(redis)] --> INIT
    INIT --> APP1[app1] & APP2[app2] & WK[worker]
    APP1 & APP2 --> NG[nginx :8000]
```
