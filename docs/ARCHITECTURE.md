# Architecture

EarlyBlip is one Python package, one Postgres database and a static front end, running on a single small
VPS behind Cloudflare. This page walks through how data moves, where the models sit, and how it is deployed.

## The whole system

```mermaid
flowchart LR
    subgraph sources[Sources]
        HN[Hacker News<br/>Algolia search API]
        GD[GDELT GKG<br/>15-minute files]
    end

    subgraph vps[VPS]
        subgraph workers[systemd workers]
            ING[ingest<br/>ledger + raw files]
            CNT[counter<br/>term counts, trends]
            OPR[operator<br/>classification, notes]
        end
        RAW[(raw files<br/>deleted after load)]
        subgraph pg[Postgres: earlyblip]
            OPS[(ops<br/>ledger, heartbeats,<br/>model call log)]
            SIL[(silver<br/>HN items,<br/>tech headlines)]
            GLD[(gold<br/>term counts, trends,<br/>classifications, notes)]
        end
        WEB[web<br/>FastAPI, read-only]
        NGX[nginx<br/>api.giriworks.com/earlyblip]
    end

    subgraph edge[Cloudflare]
        PF[Pages Function<br/>giriworks.com/earlyblip]
    end

    LLM[[model CLIs<br/>fast / mid / strong tiers]]
    U((visitor))

    HN --> ING
    GD --> ING
    ING --> RAW --> ING
    ING --> SIL
    ING --> OPS
    SIL --> CNT --> GLD
    GLD --> OPR
    SIL --> OPR
    OPR <--> LLM
    OPR --> GLD
    OPR --> OPS
    GLD --> WEB
    OPS --> WEB
    WEB --> NGX --> PF --> U
```

## Ingest: a ledger, not a cron job

Every Hacker News hour and every GDELT 15-minute file is one row in `ops.partition`. One worker plans the
rows for six months back and for every new window as time passes, and claims the newest due row first, so
live data always lands before backfill. The same code does both.

```mermaid
stateDiagram-v2
    [*] --> pending: planned
    pending --> running: claimed (lease 15 min)
    running --> done: rows committed, raw file deleted
    running --> failed: error (raw file kept)
    failed --> running: retry after backoff (2, 4, 8 min ... capped at 6 h, with jitter)
    failed --> dead: 8 attempts
    running --> pending: GDELT file not published yet
    pending --> missing: still unpublished 6 h later
    running --> pending: lease expired (worker crashed)
    done --> pending: recent HN hour, fetched once more after 48 h
    dead --> pending: requeue-dead
```

For each claim:

```mermaid
sequenceDiagram
    participant W as ingest lane
    participant L as ops.partition
    participant F as raw file on disk
    participant S as silver tables
    W->>L: claim newest due window (FOR UPDATE SKIP LOCKED)
    alt intact raw file from an earlier attempt
        W->>F: reuse it
    else
        W->>F: download, write to temp file, fsync, rename
    end
    W->>S: load rows
    W->>L: mark done (same transaction as the rows)
    W->>F: delete, add bytes to ops.bronze_ledger
    Note over W,F: a sweeper deletes any file left by a crash between commit and delete
```

Hacker News windows are split in half until no Algolia page is full, so a busy hour is never truncated. GDELT
files are filtered on raw bytes: the page title is found and matched against a technology word list before a
~15 KB line is decoded, which keeps about 90 of 1,300 rows per file.

## From words to a radar

```mermaid
flowchart TD
    A[silver.hn_item<br/>2.4M stories and comments] --> V
    B[silver.gdelt_article<br/>1.2M tech headlines] --> C
    V[vocabulary<br/>recurring title n-grams,<br/>Show HN names, GitHub repos,<br/>software-shaped tokens] --> C
    C[daily counts per term<br/>stories, comments, threads, authors,<br/>points, front page, press, tone] --> T
    T[trends per term<br/>rate per 10k posts vs own baseline,<br/>Poisson z, acceleration, breadth, novelty] --> K
    K{worth a model's time?<br/>new, surging, rising<br/>or high volume} -->|few thousand of ~84k| M
    M[classify: is it a technology,<br/>category, proper name, description] --> R
    R[rules override known mistakes<br/>bare version strings] --> G
    G[merge aliases across all names] --> TT
    TT[trends per technology<br/>lifecycle: new, surging, rising,<br/>cooling, steady] --> N
    TT --> P[co-mentions<br/>lift over chance]
    N[why-it-moved notes<br/>for the top movers] --> W[(gold, read by the site)]
    P --> W
    TT --> W
```

Every trend metric takes an `as_of` date and only reads data up to that date. The backtest in
`evaluations/detector.py` uses exactly the same function, so what was evaluated is what is shown.

## Where the models are, and what keeps them honest

```mermaid
flowchart LR
    subgraph cheap[statistics decide]
        S1[84k phrases counted]
        S2[few thousand candidates]
    end
    subgraph fast[fast tier]
        F1[classify in batches of 60<br/>with real example titles]
    end
    subgraph mid[mid tier]
        M1[merge aliases<br/>all names in one call]
    end
    subgraph reason[reasoning tier]
        R1[write notes from<br/>retrieved threads and headlines]
    end
    subgraph guard[guards]
        G1[JSON schema on every call]
        G2[exact-quote check:<br/>a quote not found verbatim is dropped]
        G3[deterministic rule overrides]
        G4[retries with backoff,<br/>fallback to a second provider]
    end
    subgraph strong[strong tier, evaluation only]
        E1[re-classify a sample]
        E2[judge every note point]
    end
    S1 --> S2 --> F1 --> G3 --> M1
    M1 --> R1 --> G2
    F1 -.-> E1
    R1 -.-> E2
```

* Model calls go through LangChain chat models (`earlyblip/llm.py`) and are given no tools. Post text is treated as untrusted data.
* Every call is logged in `ops.llm_call` with purpose, tier, latency, tokens, cost, error kind and fallback depth;
  the Live page reads it. Which provider answered is stored but never shown.
* Classifications are cached forever, so each phrase costs one call in its lifetime.

## Deployment

```mermaid
flowchart LR
    V((visitor)) --> CF[Cloudflare<br/>giriworks.com]
    CF -->|/earlyblip/*<br/>GET and HEAD only| PF[Pages Function<br/>functions/earlyblip]
    PF --> N[nginx on the VPS<br/>api.giriworks.com/earlyblip<br/>rate limits]
    N --> WEB[earlyblip-web :8015<br/>user earlyblip-web<br/>read-only DB role]
    subgraph svc[systemd]
        I[earlyblip-ingest<br/>user earlyblip]
        C[earlyblip-counter<br/>user earlyblip]
        O[earlyblip-operator<br/>root: holds model API keys,<br/>narrow write grants]
    end
    I --> DB[(Postgres)]
    C --> DB
    O --> DB
    WEB --> DB
```

| Identity | Runs | Database rights |
|---|---|---|
| `earlyblip` | ingest, counter | owns the schema |
| `root` | operator (model calls) | reads everything, writes only classifications, notes, co-mentions, trends and the call log |
| `earlyblip-web` | web | read-only, and not even the provider column of the call log |

Every unit has a memory cap and a CPU quota. The three units that run as service accounts are also sandboxed
(`ProtectSystem=strict`, `NoNewPrivileges`, `PrivateTmp`). The operator is the exception: it runs as root because
that is the only identity that can read the model API keys, so it is contained by its narrow database grants instead. The web process keeps the Live payload and the 60 most visited technology pages warm in memory,
so page loads never wait on the slower queries. Static assets carry a version tag because Cloudflare caches
them in browsers for four hours.

## Storage

| Layer | What | Size |
|---|---|---|
| raw | one file per window, only between fetch and commit | usually 0 bytes |
| silver | every HN item for six months, technology headlines with tone | the bulk, grows with time |
| gold | term vocabulary (~84k), daily counts (~4M rows), trends, classifications, notes | small |

Trigram indexes on story titles and headlines let the technology pages search by alias without scanning.
