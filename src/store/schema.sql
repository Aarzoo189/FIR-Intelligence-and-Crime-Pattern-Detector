-- store/schema.sql — SQLite DDL for the FIR Intel case store.
--
-- Rule 5: every result table is INSERT-only and versioned. Nothing here is
-- ever UPDATEd or DELETEd except firs.status (source data, audit-logged).

CREATE TABLE IF NOT EXISTS firs (
    fir_id            TEXT PRIMARY KEY,
    district          TEXT NOT NULL,
    police_station    TEXT NOT NULL,
    date_reported     TEXT NOT NULL,
    date_occurred     TEXT NOT NULL,
    raw_json          TEXT NOT NULL,      -- the record exactly as it arrived
    narrative         TEXT NOT NULL,
    language          TEXT,
    -- awaiting_extraction -> extracted (by the LLM). The rule baseline never
    -- changes status, so the LLM always gets the FIRs it has not read yet.
    status            TEXT NOT NULL DEFAULT 'awaiting_extraction',
    ingested_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_firs_status ON firs(status);

CREATE TABLE IF NOT EXISTS extractions (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    fir_id           TEXT NOT NULL REFERENCES firs(fir_id),
    version          INTEGER NOT NULL,
    stage            TEXT NOT NULL,       -- 'rule_baseline' | 'ollama_v1' | ...
    payload_json     TEXT NOT NULL,       -- full validated payload
    accepted         INTEGER NOT NULL,
    reasons_json     TEXT,                -- validator reasons when rejected
    produced_by      TEXT NOT NULL,
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_ext_fir ON extractions(fir_id, accepted);

-- One row per engine run; the snapshot is what the API, LLM runner and eval read.
CREATE TABLE IF NOT EXISTS runs (
    version        INTEGER PRIMARY KEY,
    produced_by    TEXT NOT NULL,
    summary_json   TEXT NOT NULL,
    snapshot_json  TEXT NOT NULL,
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS links (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    version       INTEGER NOT NULL,
    fir_a         TEXT NOT NULL,
    fir_b         TEXT NOT NULL,
    score         REAL NOT NULL,
    tier          TEXT NOT NULL,          -- strong | review | weak
    evidence_json TEXT NOT NULL,
    produced_by   TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_links_ver ON links(version, fir_a, fir_b);

CREATE TABLE IF NOT EXISTS clusters (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    version       INTEGER NOT NULL,
    cluster_key   TEXT NOT NULL,          -- stable: smallest member FIR id
    cluster_label TEXT NOT NULL,          -- display label for this run: C01..
    fir_id        TEXT NOT NULL,
    role          TEXT NOT NULL,          -- member | suggested
    produced_by   TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS offenders (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    version        INTEGER NOT NULL,
    kind           TEXT NOT NULL,
    value          TEXT NOT NULL,
    cluster_key    TEXT NOT NULL,
    firs_json      TEXT NOT NULL,
    fir_count      INTEGER NOT NULL,
    districts_json TEXT NOT NULL,
    last_seen      TEXT NOT NULL,
    loss_inr       INTEGER NOT NULL,
    produced_by    TEXT NOT NULL,
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS station_stats (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    version        INTEGER NOT NULL,
    district       TEXT NOT NULL,
    station        TEXT NOT NULL,
    stats_json     TEXT NOT NULL,
    produced_by    TEXT NOT NULL,
    created_at     TEXT NOT NULL
);

-- LLM-written station summaries, accepted only when every number checks out.
CREATE TABLE IF NOT EXISTS summaries (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    district       TEXT NOT NULL,
    station        TEXT NOT NULL,
    run_version    INTEGER NOT NULL,
    text           TEXT NOT NULL,
    produced_by    TEXT NOT NULL,
    created_at     TEXT NOT NULL
);

-- Investigator decisions. The latest row per (entity_type, entity_id) wins.
--   entity_type 'link'        entity_id 'FIR_A|FIR_B'   (sorted)
--   entity_type 'suggestion'  entity_id 'ANCHOR_FIR|FIR' (anchor = cluster key)
--   entity_type 'identifier'  entity_id 'phone|NUMBER' or 'upi|ID' (rejected = never links)
CREATE TABLE IF NOT EXISTS decisions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id   TEXT NOT NULL,
    decision    TEXT NOT NULL,            -- confirmed | rejected
    reason      TEXT,
    analyst     TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

-- Eval scores (aggregates only; per-gang answers never leave eval/).
CREATE TABLE IF NOT EXISTS eval_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_version  INTEGER NOT NULL,
    metrics_json TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    action       TEXT NOT NULL,
    target       TEXT NOT NULL,
    ok           INTEGER NOT NULL,
    details_json TEXT,
    actor        TEXT,
    created_at   TEXT NOT NULL
);
