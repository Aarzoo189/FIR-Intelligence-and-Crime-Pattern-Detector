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
