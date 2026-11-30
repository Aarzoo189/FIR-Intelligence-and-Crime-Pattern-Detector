"""eval/heldout.py — score the tool on the held-out test set.

    python -m src.eval.heldout                 # rules only
    python -m src.eval.heldout --llm           # rules, then the Ollama model on every FIR
    python -m src.eval.heldout --llm --resume  # continue an interrupted LLM run

Builds a separate database (fir_intel_heldout.db) from src/data/heldout/firs.json,
scores it against src/data/heldout/answer_key/, and stores the aggregate scores
in the main database too (tagged dataset="heldout") so the dashboard can show
them next to the development-set scores.
"""
import argparse
import json
import sys
from pathlib import Path

from src import settings
from src.eval.harness import aggregate, evaluate, report
from src.store import db

HELDOUT_DIR = settings.data_dir() / "heldout"
HELDOUT_DB = settings.PROJECT_ROOT / "fir_intel_heldout.db"


def _fresh_db(path: Path):
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(path) + suffix)
        if p.exists():
            p.unlink()


def score(conn, mode: str) -> dict:
    snap = db.latest_run(conn)
    ev = evaluate(snap, HELDOUT_DIR)
    agg = {**aggregate(ev), "dataset": "heldout", "mode": mode,
           "extraction_stages": snap["extraction_stages"]}
    db.save_eval(conn, snap["version"], agg)
    main = db.init_db(settings.db_path())
    db.save_eval(main, snap["version"], agg)
    main.close()
    print(f"\n--- held-out, {mode} ---")
    print(report(ev, snap))
    return {"ev": ev, "agg": agg}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--llm", action="store_true", help="also run the Ollama model on every held-out FIR")
    ap.add_argument("--model", default=None)
    ap.add_argument("--resume", action="store_true", help="keep the existing held-out database (continue an LLM run)")
    ap.add_argument("--regenerate", action="store_true", help="rewrite the held-out set from the generator first")
    a = ap.parse_args(argv)

    if a.regenerate or not (HELDOUT_DIR / "firs.json").exists():
        from src.eval.freeze import FrozenDatasetError
        from src.eval.generate_heldout import write
        try:
            write(HELDOUT_DIR)
        except FrozenDatasetError as e:
            print(e, file=sys.stderr)
            return 2
        print(f"generated the held-out set in {HELDOUT_DIR}")

    if not a.resume:
        _fresh_db(HELDOUT_DB)
        from src.pipeline import run
        run(db_path=HELDOUT_DB, firs_path=HELDOUT_DIR / "firs.json", do_eval=False, quiet=True)
    conn = db.init_db(HELDOUT_DB)
    print(f"held-out database: {HELDOUT_DB} ({db.count_firs(conn)} FIRs)")
    results = {}
    if not a.resume:
        results["rules"] = score(conn, "rules")

    if a.llm:
        from src import service
        from src.llm import ollama
        from src.llm.extract import extract_pending
        st = ollama.status()
        if not st["reachable"]:
            print(st["error"], file=sys.stderr)
            return 1
        model = a.model or st["model"]
        n = db.count_firs(conn)
        print(f"\nrunning {model} on the held-out FIRs (about 30-60 s each) ...", flush=True)
        done = [0]

        def show(r):
            done[0] += 1
            print(f"  [{done[0]}] {'OK ' if r['accepted'] else 'REJ'} {r['fir_id']} attempts={r['attempts']} {r['seconds']}s", flush=True)
        rep = extract_pending(conn, n, model, on_result=show)
        print(f"accepted {rep['accepted']}/{rep['processed']}")
        service.run_linking(conn, actor=f"ollama:{model}")
        results["rules+llm"] = score(conn, f"rules+llm ({model})")
    conn.close()
    out = HELDOUT_DIR / "last_scores.json"
    out.write_text(json.dumps({k: v["agg"] for k, v in results.items()}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
