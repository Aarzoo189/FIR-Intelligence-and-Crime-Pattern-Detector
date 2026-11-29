"""store/db.py — the only module that talks SQL.

Result tables are insert-only (Rule 5). The one UPDATE is firs.status, and
every status change is written to audit_log.
"""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

_SCHEMA = Path(__file__).with_name("schema.sql")

# Extraction stages ranked by trust. An LLM extraction always beats the rule
# baseline for the same FIR; within a stage the newest version wins.
STAGE_RANK = {"rule_baseline": 0}
DEFAULT_LLM_RANK = 10


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else str(o))


def init_db(path: str | Path) -> sqlite3.Connection:
    path = str(path)
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL") if path != ":memory:" else None
    conn.executescript(_SCHEMA.read_text(encoding="utf-8"))
    return conn


# ---------------------------------------------------------------- audit

def audit(conn, action: str, target: str, ok: bool, details=None, actor: str | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_log (action, target, ok, details_json, actor, created_at) VALUES (?,?,?,?,?,?)",
        (action, target, int(bool(ok)), _dumps(details) if details is not None else None, actor, _now()),
    )
    conn.commit()


def recent_audit(conn, limit: int = 50) -> list[dict]:
    rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["details"] = json.loads(d.pop("details_json")) if d["details_json"] else None
        d["ok"] = bool(d["ok"])
        out.append(d)
    return out


# ---------------------------------------------------------------- FIRs

def upsert_fir(conn, raw: dict) -> bool:
    """Insert or refresh a source FIR. Status is never touched on refresh.

    Returns True when the FIR is new.
    """
    existed = conn.execute("SELECT 1 FROM firs WHERE fir_id=?", (raw["fir_id"],)).fetchone() is not None
    conn.execute(
        """
        INSERT INTO firs (fir_id, district, police_station, date_reported, date_occurred,
                          raw_json, narrative, language, status, ingested_at)
        VALUES (?,?,?,?,?,?,?,?, 'awaiting_extraction', ?)
        ON CONFLICT(fir_id) DO UPDATE SET
            district=excluded.district, police_station=excluded.police_station,
            date_reported=excluded.date_reported, date_occurred=excluded.date_occurred,
            raw_json=excluded.raw_json, narrative=excluded.narrative,
            language=excluded.language, ingested_at=excluded.ingested_at
        """,
        (raw["fir_id"], raw["district"], raw["police_station"], raw["date_reported"],
         raw["date_occurred"], _dumps(raw), raw["narrative"], raw.get("language"), _now()),
    )
    return not existed


def count_firs(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM firs").fetchone()[0]


def get_raw_fir(conn, fir_id: str) -> dict | None:
    row = conn.execute("SELECT raw_json, status FROM firs WHERE fir_id=?", (fir_id,)).fetchone()
    if not row:
        return None
    raw = json.loads(row["raw_json"])
    raw["_status"] = row["status"]
    return raw


def all_raw_firs(conn) -> list[dict]:
    rows = conn.execute("SELECT raw_json, status FROM firs ORDER BY rowid").fetchall()
    out = []
    for r in rows:
        raw = json.loads(r["raw_json"])
        raw["_status"] = r["status"]
        out.append(raw)
    return out


def firs_by_status(conn, status: str, limit: int | None = None) -> list[dict]:
    q = "SELECT raw_json FROM firs WHERE status=? ORDER BY date_reported, fir_id"
    args: tuple = (status,)
    if limit:
        q += " LIMIT ?"
        args += (int(limit),)
    return [json.loads(r["raw_json"]) for r in conn.execute(q, args).fetchall()]


def status_counts(conn) -> dict:
    return {r[0]: r[1] for r in conn.execute("SELECT status, COUNT(*) FROM firs GROUP BY status")}


def set_fir_status(conn, fir_id: str, status: str, actor: str) -> None:
    old = conn.execute("SELECT status FROM firs WHERE fir_id=?", (fir_id,)).fetchone()
    conn.execute("UPDATE firs SET status=? WHERE fir_id=?", (status, fir_id))
    conn.commit()
    audit(conn, "status_change", fir_id, True, {"from": old["status"] if old else None, "to": status}, actor)


# ---------------------------------------------------------------- extractions

def next_extraction_version(conn) -> int:
    return (conn.execute("SELECT MAX(version) FROM extractions").fetchone()[0] or 0) + 1


def save_extraction(conn, fir_id: str, payload: dict, stage: str, produced_by: str,
                    accepted: bool, reasons: list | None = None, version: int | None = None) -> int:
    if version is None:
        version = next_extraction_version(conn)
    cur = conn.execute(
        """INSERT INTO extractions (fir_id, version, stage, payload_json, accepted, reasons_json,
                                    produced_by, created_at) VALUES (?,?,?,?,?,?,?,?)""",
        (fir_id, version, stage, _dumps(payload), int(bool(accepted)),
         _dumps(reasons) if reasons else None, produced_by, _now()),
    )
    conn.commit()
    return cur.lastrowid


def best_extractions(conn) -> dict[str, dict]:
    """fir_id -> the most trusted accepted extraction (LLM over baseline, newest first)."""
    rows = conn.execute(
        "SELECT fir_id, version, stage, payload_json, produced_by, created_at "
        "FROM extractions WHERE accepted=1"
    ).fetchall()
    best: dict[str, tuple] = {}
    for r in rows:
        rank = (STAGE_RANK.get(r["stage"], DEFAULT_LLM_RANK), r["version"])
        if r["fir_id"] not in best or rank > best[r["fir_id"]][0]:
            best[r["fir_id"]] = (rank, r)
    out = {}
    for fid, (_, r) in best.items():
        out[fid] = {"stage": r["stage"], "version": r["version"], "produced_by": r["produced_by"],
                    "created_at": r["created_at"], "payload": json.loads(r["payload_json"])}
    return out


def has_accepted_extraction(conn, fir_id: str, stage: str | None = None) -> bool:
    q, args = "SELECT 1 FROM extractions WHERE fir_id=? AND accepted=1", [fir_id]
    if stage:
        q += " AND stage=?"
        args.append(stage)
    return conn.execute(q, args).fetchone() is not None


def rejected_attempts(conn, stage: str) -> dict[str, int]:
    """fir_id -> number of rejected extractions at this stage (for retry budgets)."""
    return {r[0]: r[1] for r in conn.execute(
        "SELECT fir_id, COUNT(*) FROM extractions WHERE stage=? AND accepted=0 GROUP BY fir_id", (stage,))}


def extraction_history(conn, fir_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT id, version, stage, accepted, reasons_json, produced_by, created_at "
        "FROM extractions WHERE fir_id=? ORDER BY id", (fir_id,)).fetchall()
    return [{**dict(r), "accepted": bool(r["accepted"]),
             "reasons_json": json.loads(r["reasons_json"]) if r["reasons_json"] else []} for r in rows]


# ---------------------------------------------------------------- decisions

def add_decision(conn, entity_type: str, entity_id: str, decision: str, reason: str, analyst: str) -> int:
    cur = conn.execute(
        "INSERT INTO decisions (entity_type, entity_id, decision, reason, analyst, created_at) VALUES (?,?,?,?,?,?)",
        (entity_type, entity_id, decision, reason or "", analyst, _now()),
    )
    conn.commit()
    return cur.lastrowid


def latest_decisions(conn) -> dict[tuple[str, str], dict]:
    """(entity_type, entity_id) -> newest decision row."""
    out = {}
    for r in conn.execute("SELECT * FROM decisions ORDER BY id"):
        out[(r["entity_type"], r["entity_id"])] = dict(r)
    return out


def decision_log(conn, limit: int = 100) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM decisions ORDER BY id DESC LIMIT ?", (limit,))]


# ---------------------------------------------------------------- runs

def next_run_version(conn) -> int:
    return (conn.execute("SELECT MAX(version) FROM runs").fetchone()[0] or 0) + 1


def save_run(conn, version: int, produced_by: str, snapshot: dict, summary: dict) -> None:
    now = _now()
    conn.execute(
        "INSERT INTO runs (version, produced_by, summary_json, snapshot_json, created_at) VALUES (?,?,?,?,?)",
        (version, produced_by, _dumps(summary), _dumps(snapshot), now),
    )
    conn.executemany(
        "INSERT INTO links (version, fir_a, fir_b, score, tier, evidence_json, produced_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
        [(version, l["a"], l["b"], l["score"], l["tier"], _dumps(l["evidence"]), produced_by, now)
         for l in snapshot["links"]],
    )
    rows = []
    for c in snapshot["clusters"]:
        rows += [(version, c["key"], c["label"], f, "member", produced_by, now) for f in c["firs"]]
        rows += [(version, c["key"], c["label"], s["fir"], "suggested", produced_by, now) for s in c["suggested"]]
    conn.executemany(
        "INSERT INTO clusters (version, cluster_key, cluster_label, fir_id, role, produced_by, created_at) VALUES (?,?,?,?,?,?,?)",
        rows,
    )
    conn.executemany(
        """INSERT INTO offenders (version, kind, value, cluster_key, firs_json, fir_count, districts_json,
                                  last_seen, loss_inr, produced_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        [(version, o["kind"], o["value"], o["cluster_key"], _dumps(o["firs"]), o["fir_count"],
          _dumps(o["districts"]), o["last_seen"], o["loss_inr"], produced_by, now) for o in snapshot["offenders"]],
    )
    conn.executemany(
        "INSERT INTO station_stats (version, district, station, stats_json, produced_by, created_at) VALUES (?,?,?,?,?,?)",
        [(version, s["district"], s["station"], _dumps(s), produced_by, now) for s in snapshot["stations"]],
    )
    conn.commit()


def latest_run(conn) -> dict | None:
    row = conn.execute("SELECT * FROM runs ORDER BY version DESC LIMIT 1").fetchone()
    if not row:
        return None
    snap = json.loads(row["snapshot_json"])
    snap["version"] = row["version"]
    snap["created_at"] = row["created_at"]
    snap["summary"] = json.loads(row["summary_json"])
    return snap


def run_history(conn) -> list[dict]:
    return [{"version": r["version"], "produced_by": r["produced_by"], "created_at": r["created_at"],
             **json.loads(r["summary_json"])}
            for r in conn.execute("SELECT version, produced_by, summary_json, created_at FROM runs ORDER BY version DESC")]


# ---------------------------------------------------------------- summaries / eval

def save_summary(conn, district: str, station: str, run_version: int, text: str, produced_by: str) -> int:
    cur = conn.execute(
        "INSERT INTO summaries (district, station, run_version, text, produced_by, created_at) VALUES (?,?,?,?,?,?)",
        (district, station, run_version, text, produced_by, _now()),
    )
    conn.commit()
    return cur.lastrowid


def latest_summaries(conn, run_version: int) -> dict[tuple[str, str], dict]:
    """Summaries written against this run's figures (older runs' numbers may be stale)."""
    out = {}
    for r in conn.execute("SELECT * FROM summaries WHERE run_version=? ORDER BY id", (run_version,)):
        out[(r["district"], r["station"])] = dict(r)
    return out


def save_eval(conn, run_version: int, metrics: dict) -> None:
    conn.execute("INSERT INTO eval_runs (run_version, metrics_json, created_at) VALUES (?,?,?)",
                 (run_version, _dumps(metrics), _now()))
    conn.commit()


def latest_eval(conn, dataset: str = "dev", mode: str | None = None) -> dict | None:
    """Newest stored scores for a dataset ('dev' = the development set, 'heldout' = the test set)."""
    for row in conn.execute("SELECT * FROM eval_runs ORDER BY id DESC"):
        m = json.loads(row["metrics_json"])
        got = m.get("mode", "")
        mode_ok = mode is None or got == mode or (mode.endswith("*") and got.startswith(mode[:-1]))
        if m.get("dataset", "dev") == dataset and mode_ok:
            return {"run_version": row["run_version"], "created_at": row["created_at"], **m}
    return None
