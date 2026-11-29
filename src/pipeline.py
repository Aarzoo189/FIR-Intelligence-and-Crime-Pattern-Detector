"""src/pipeline.py — one command for the whole offline run.

    python -m src.pipeline [--db PATH] [--firs PATH] [--out results.json] [--no-eval]

ingest firs.json -> seed rule baseline (only FIRs with no extraction yet)
-> engine run (applies Bob's extractions and investigator decisions)
-> eval against the answer key -> optional results.json export.
"""
import argparse
import json
import os
import sys

from src import settings
from src.engine.run import run_engine
from src.engine.seed_baseline import seed_baseline
from src.ingest.loader import ingest
from src.store import db


def run(db_path=None, firs_path=None, out=None, do_eval=True, quiet=False) -> dict:
    conn = db.init_db(db_path or settings.db_path())
    rep = ingest(conn, firs_path or settings.data_dir() / "firs.json", settings.data_dir())
    passed, failed = seed_baseline(conn)
    snap = run_engine(conn)
    ev = None
    if do_eval:
        from src.eval.harness import aggregate, evaluate, report  # eval/ is the only reader of the answer key
        ev = evaluate(snap)
        db.save_eval(conn, snap["version"], aggregate(ev))
    conn.close()

    if not quiet:
        print(f"ingested {rep['loaded']} FIRs ({rep['new']} new, {len(rep['rejects'])} rejected); "
              f"baseline seeded {passed} (failed {failed})")
        print(report(ev, snap) if ev else f"run v{snap['version']}: {snap['summary']}")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump({**snap, "rejects": rep["rejects"], "eval": ev}, fh, ensure_ascii=False, indent=1)
    return {"snapshot": snap, "eval": ev, "ingest": rep}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", help="SQLite path (default FIR_INTEL_DB or ./fir_intel.db)")
    ap.add_argument("--firs", help="firs.json path (default src/data/firs.json)")
    ap.add_argument("--out", help="also write a results.json export")
    ap.add_argument("--no-eval", action="store_true", help="skip scoring against the answer key")
    a = ap.parse_args(argv)
    if a.db:
        os.environ["FIR_INTEL_DB"] = a.db
    run(a.db, a.firs, a.out, not a.no_eval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
