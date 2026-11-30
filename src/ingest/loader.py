"""ingest/loader.py — load, validate and de-duplicate firs.json.

    python -m src.ingest.loader [path/to/firs.json]

loads every valid FIR into the store with status 'awaiting_extraction'
(existing FIRs keep their status) and prints a reject summary.
"""
import json
import sys
from datetime import datetime
from pathlib import Path

from src.ingest.normalize import normalize_fir

REQUIRED = [
    "fir_id", "district", "police_station", "date_reported", "date_occurred",
    "sections", "complainant", "accused", "property", "narrative",
]


def _check(r: dict, gazetteer: dict | None) -> str | None:
    missing = [k for k in REQUIRED if k not in r]
    if missing:
        return f"missing {missing}"
    if not str(r["narrative"]).strip():
        return "empty narrative"
    for k in ("date_reported", "date_occurred"):
        try:
            datetime.fromisoformat(r[k])
        except (TypeError, ValueError):
            return f"bad date in {k}: {r[k]!r}"
    if gazetteer is not None:
        stations = gazetteer.get(r["district"])
        if stations is None:
            return f"unknown district {r['district']!r}"
        if r["police_station"] not in stations:
            return f"unknown police station {r['police_station']!r} in {r['district']}"
    return None


LANGUAGES = {"en", "hinglish", "hi"}
ACCUSED_STATUS = {"known", "suspected", "unknown"}
MIN_NARRATIVE = 30


def record_problems(r, gazetteer: dict | None) -> list[str]:
    """Every problem with one raw FIR record (stricter than the bulk loader; used for new FIRs)."""
    if not isinstance(r, dict):
        return ["record must be a JSON object"]
    first = _check(r, gazetteer)
    if first and first.startswith("missing"):
        return [first]
    out = [first] if first else []
    if not str(r["fir_id"]).strip() or len(str(r["fir_id"])) > 40:
        out.append("fir_id must be 1-40 characters")
    if not isinstance(r["sections"], list) or not r["sections"] or not all(isinstance(s, str) and s.strip() for s in r["sections"]):
        out.append("sections must be a non-empty list of section strings, e.g. [\"BNS 303(2)\"]")
    c = r["complainant"]
    if not isinstance(c, dict) or not str(c.get("name") or "").strip():
        out.append("complainant.name is required")
    elif c.get("age") not in (None, "") and not (isinstance(c["age"], int) and 0 < c["age"] < 120):
        out.append("complainant.age must be a whole number between 1 and 119")
    if not isinstance(r["accused"], list):
        out.append("accused must be a list (use [] if nobody is named)")
    else:
        for i, a in enumerate(r["accused"]):
            if not isinstance(a, dict):
                out.append(f"accused[{i}] must be an object")
            elif a.get("status", "unknown") not in ACCUSED_STATUS:
                out.append(f"accused[{i}].status must be one of {sorted(ACCUSED_STATUS)}")
    p = r["property"]
    if not isinstance(p, dict) or not str(p.get("type") or "").strip():
        out.append("property.type is required")
    elif p.get("value_inr") is not None and not (isinstance(p["value_inr"], int) and p["value_inr"] >= 0):
        out.append("property.value_inr must be a whole number of rupees (0 or more)")
    if len(str(r["narrative"]).strip()) < MIN_NARRATIVE:
        out.append(f"narrative is too short (at least {MIN_NARRATIVE} characters)")
    if r.get("language") not in (None, "") and r["language"] not in LANGUAGES:
        out.append(f"language must be one of {sorted(LANGUAGES)}")
    today = datetime.now().date().isoformat()
    for k in ("date_reported", "date_occurred"):
        if isinstance(r.get(k), str) and len(r[k]) == 10 and r[k] > today:
            out.append(f"{k} is in the future")
    for k in ("time_reported", "time_occurred"):
        v = r.get(k)
        if v not in (None, ""):
            try:
                datetime.strptime(v, "%H:%M")
            except (TypeError, ValueError):
                out.append(f"{k} must be HH:MM")
    if not out and r["date_reported"] < r["date_occurred"]:
        out.append("date_reported is before date_occurred")
    return out


def ingest_records(conn, records: list, data_dir: Path) -> list[dict]:
    """Add new FIR records (from the dashboard). Existing FIR ids are never overwritten.

    Returns one result per record: {fir_id, ok, reasons}.
    """
    from src.store import db

    gaz = load_gazetteer(data_dir)
    results, seen = [], set()
    for r in records:
        fid = r.get("fir_id") if isinstance(r, dict) else None
        reasons = record_problems(r, gaz)
        if not reasons and fid in seen:
            reasons = ["duplicate fir_id in this upload"]
        if not reasons and db.get_raw_fir(conn, fid) is not None:
            reasons = ["a FIR with this fir_id already exists"]
        if not reasons:
            r = {**r, "fir_id": fid.strip(), "accused": r["accused"] or
                 [{"name": "Unknown", "alias": None, "father_name": None, "phone": None, "status": "unknown"}]}
            db.upsert_fir(conn, r)
            seen.add(r["fir_id"])
        results.append({"fir_id": fid, "ok": not reasons, "reasons": reasons})
    conn.commit()
    return results


def load_gazetteer(data_dir: Path) -> dict | None:
    p = Path(data_dir) / "gazetteer.json"
    if not p.is_file():
        return None
    g = json.loads(p.read_text(encoding="utf-8"))
    return {d["name"]: set(d["police_stations"]) for d in g["districts"]}


def load(firs_path: str | Path, gazetteer: dict | None = None):
    """Return (normalised_firs, rejects, raw_valid)."""
    firs_path = Path(firs_path)
    if firs_path.is_dir():
        firs_path = firs_path / "firs.json"
    raw_all = json.loads(firs_path.read_text(encoding="utf-8"))

    firs, rejects, raw_valid, seen = [], [], [], set()
    for r in raw_all:
        reason = _check(r, gazetteer)
        if reason is None and r["fir_id"] in seen:
            reason = "duplicate fir_id"
        if reason:
            rejects.append({"fir_id": r.get("fir_id"), "reason": reason})
            continue
        seen.add(r["fir_id"])
        raw_valid.append(r)
        firs.append(normalize_fir(r))
    return firs, rejects, raw_valid


def ingest(conn, firs_path: str | Path, data_dir: Path) -> dict:
    """Load firs.json into the store. Returns a small report."""
    from src.store import db

    firs, rejects, raw_valid = load(firs_path, load_gazetteer(data_dir))
    new = sum(db.upsert_fir(conn, r) for r in raw_valid)
    conn.commit()
    db.audit(conn, "ingest", str(firs_path), True,
             {"loaded": len(raw_valid), "new": new, "rejects": rejects}, "loader")
    return {"loaded": len(raw_valid), "new": new, "rejects": rejects}


if __name__ == "__main__":
    from src import settings
    from src.store import db

    path = sys.argv[1] if len(sys.argv) > 1 else settings.data_dir() / "firs.json"
    conn = db.init_db(settings.db_path())
    rep = ingest(conn, path, settings.data_dir())
    print(f"loaded {rep['loaded']} FIRs ({rep['new']} new), rejected {len(rep['rejects'])}")
    for r in rep["rejects"]:
        print("  reject", r)
