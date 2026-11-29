"""Run a local Ollama model in place of Bob.

    python -m src.llm status
    python -m src.llm extract   [--n 20] [--model qwen2.5:7b] [--attempts 2] [--retry-failed] [--no-link]
    python -m src.llm summarize [--district Agra] [--model qwen2.5:7b]

`extract` processes FIRs still awaiting extraction, then re-runs linking so
the dashboard shows the new clusters (skip with --no-link).
"""
import argparse
import sys

from src import service, settings
from src.llm import ollama
from src.store import db


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.llm", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default=None, help=f"Ollama model (default OLLAMA_MODEL or {ollama.default_model()})")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    e = sub.add_parser("extract")
    e.add_argument("--n", type=int, default=10, help="FIRs to process (default 10)")
    e.add_argument("--attempts", type=int, default=2, help="tries per FIR incl. one fix-up (default 2)")
    e.add_argument("--retry-failed", action="store_true", help="also retry FIRs that failed before")
    e.add_argument("--no-link", action="store_true", help="do not re-run linking afterwards")
    s = sub.add_parser("summarize")
    s.add_argument("--district", default=None)
    a = ap.parse_args(argv)

    st = ollama.status()
    if a.cmd == "status":
        print(st)
        return 0 if st["reachable"] else 1
    if not st["reachable"]:
        print(st["error"], file=sys.stderr)
        return 1
    model = a.model or ollama.default_model()
    if model not in st["models"] and f"{model}:latest" not in st["models"]:
        print(f"model {model!r} is not pulled. Run: ollama pull {model}   (available: {st['models']})", file=sys.stderr)
        return 1

    conn = db.init_db(settings.db_path())
    if db.count_firs(conn) == 0:
        print("No FIRs in the store. Run `python -m src.pipeline` first.", file=sys.stderr)
        return 1

    if a.cmd == "extract":
        from src.llm.extract import extract_pending

        def show(r):
            mark = "OK " if r["accepted"] else "REJ"
            print(f"  {mark} {r['fir_id']}  attempts={r['attempts']}  {r['seconds']}s"
                  + ("" if r["accepted"] else f"  -> {r['reasons'][:2]}"), flush=True)

        print(f"extracting up to {a.n} FIRs with {model} ...", flush=True)
        rep = extract_pending(conn, a.n, model, a.attempts, a.retry_failed, on_result=show)
        print(f"accepted {rep['accepted']}/{rep['processed']}"
              + (f"; {rep['skipped_after_failures']} FIRs skipped after earlier failures (use --retry-failed)"
                 if rep["skipped_after_failures"] else ""))
        if rep["accepted"] and not a.no_link:
            r = service.run_linking(conn, actor=f"ollama:{model}")
            print(f"re-linked: run v{r['version']} clusters={r['clusters'] if isinstance(r['clusters'], int) else len(r['clusters'])}"
                  f" links={r['links']} stages={r['extraction_stages']}")
    else:
        from src.llm.summarize import summarize_all
        def show(r):
            print(f"  {'OK ' if r['accepted'] else 'REJ'} {r['station']}, {r['district']}: {r['text'][:110]}", flush=True)
        rep = summarize_all(conn, a.district, model, on_result=show)
        print(f"accepted {rep['accepted']}/{rep['processed']} summaries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
