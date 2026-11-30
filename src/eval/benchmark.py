"""eval/benchmark.py — one command that scores the tool on both frozen datasets.

    python -m src.eval                        # development + held-out: keyword rules and trained classifier
    python -m src.eval --dataset heldout      # one dataset (see DATASET_DIRS)
    python -m src.eval --llm                  # also run the Ollama model (about 30 s per FIR)
    python -m src.eval --save                 # write src/eval/baselines/baseline.json
    python -m src.eval --save --label v2      # ... as baselines/v2.json
    python -m src.eval --compare src/eval/baselines/baseline.json   # diff against a saved run

What it does
  1. Verifies the frozen manifest (freeze.py). If either dataset changed, it stops.
  2. For each dataset builds a scratch database in a temp folder, runs the normal
     pipeline on it and scores it with harness.evaluate(). The real databases
     (fir_intel.db, fir_intel_heldout.db) are never touched.
  3. Prints one table and optionally saves the numbers as JSON.

The answer keys are opened only through harness.evaluate() (Rule 1), and this
file lives in eval/. Use it for every change to the tool: run before, run after,
compare. Never tune on the held-out numbers.
"""
import argparse
import contextlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from src import settings
from src.engine import ml
from src.eval import freeze
from src.eval.harness import aggregate, evaluate
from src.store import db

BASELINE_DIR = Path(__file__).resolve().parent / "baselines"

DATASET_DIRS = {"development": lambda: settings.data_dir(), "heldout": lambda: settings.data_dir() / "heldout",
                "enhanced_v1": lambda: settings.data_dir() / "enhanced_v1",
                "enhanced_v1_imperfect": lambda: settings.data_dir() / "enhanced_v1_imperfect",
                "unseen_v1": lambda: settings.data_dir() / "unseen_v1"}
FROZEN = ["development", "heldout"]      # what `--dataset all` scores; enhanced sets are opt-in until frozen

SHORT = {"development": "dev", "heldout": "held", "enhanced_v1": "enh", "enhanced_v1_imperfect": "imperf", "unseen_v1": "unseen"}

# metric path -> (label, higher_is_better)
METRICS = {
    "n": ("FIRs scored", None),
    "crime_type_accuracy": ("Crime type accuracy", True),
    "auto.precision": ("Auto links: precision", True),
    "auto.recall": ("Auto links: recall", True),
    "auto.f1": ("Auto links: F1", True),
    "with_suggestions.precision": ("+ suggestions: precision", True),
    "with_suggestions.recall": ("+ suggestions: recall", True),
    "with_suggestions.f1": ("+ suggestions: F1", True),
    "gangs_recovered": ("Gangs recovered (pure)", True),
    "gang_firs_linked": ("Gang FIRs linked automatically", True),
    "suggestions_correct": ("Correct review suggestions", True),
    "none_in_clusters": ("Unrelated FIRs put in a gang", False),
}


def _get(d: dict, path: str):
    for k in path.split("."):
        d = d[k]
    return d


@contextlib.contextmanager
def _classifier(mode: str):
    old = os.environ.get("FIR_INTEL_CRIME_CLASSIFIER")
    os.environ["FIR_INTEL_CRIME_CLASSIFIER"] = mode
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("FIR_INTEL_CRIME_CLASSIFIER", None)
        else:
            os.environ["FIR_INTEL_CRIME_CLASSIFIER"] = old


def score_dataset(name: str, llm: bool = False, model: str | None = None) -> dict:
    """Return {mode: {"metrics": aggregate, "detail": full evaluation}} for one dataset.

    "rules" uses only the keyword rules. "ml" is the app's default: the trained crime
    classifier. The classifier was trained on the development set, so its development
    score is in-sample. The classifier mode is always set here, never taken from the
    caller's environment, so saved numbers are comparable."""
    from src.pipeline import run  # imported here: pipeline pulls in the engine

    data_dir = DATASET_DIRS[name]()
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        for mode in ("rules", "ml"):
            if mode == "ml" and ml.load_crime_classifier() is None:
                continue
            path = Path(tmp) / f"{name}-{mode}.db"
            with _classifier(mode):
                snap = run(db_path=path, firs_path=data_dir / "firs.json", do_eval=False, quiet=True)["snapshot"]
            ev = evaluate(snap, data_dir)
            out[mode] = {"metrics": {**aggregate(ev), "extraction_stages": snap["extraction_stages"]}, "detail": ev}

        if llm:
            from src import service
            from src.llm import ollama
            from src.llm.extract import extract_pending
            st = ollama.status()
            if not st["reachable"]:
                raise RuntimeError(f"Ollama is not reachable: {st['error']}")
            model = model or st["model"]
            conn = db.init_db(path)
            n = db.count_firs(conn)
            done = [0]

            def show(r):
                done[0] += 1
                print(f"  [{name} {done[0]}/{n}] {'OK ' if r['accepted'] else 'REJ'} {r['fir_id']} {r['seconds']}s", flush=True)

            with _classifier(mode):      # the app default underneath the model
                extract_pending(conn, n, model, on_result=show)
                service.run_linking(conn, actor=f"ollama:{model}")
            snap = db.latest_run(conn)
            conn.close()
            ev = evaluate(snap, data_dir)
            out[f"{mode}+llm ({model})"] = {
                "metrics": {**aggregate(ev), "extraction_stages": snap["extraction_stages"]}, "detail": ev}
    return out


def _git_commit() -> str | None:
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=settings.PROJECT_ROOT,
                           capture_output=True, text=True, timeout=5)
        return r.stdout.strip() or None
    except Exception:
        return None


def table(results: dict) -> str:
    cols = [(ds, mode) for ds, modes in results.items() for mode in modes]
    head = ["Measure"] + [f"{SHORT.get(ds, ds)} / {mode.split(' ')[0]}" for ds, mode in cols]
    rows = []
    for path, (label, _) in METRICS.items():
        rows.append([label] + [str(_get(results[ds][mode]["metrics"], path)) for ds, mode in cols])
    gl = ["Gangs total"] + [str(results[ds][mode]["metrics"]["gangs_total"]) for ds, mode in cols]
    rows.append(gl)
    widths = [max(len(r[i]) for r in rows + [head]) for i in range(len(head))]
    fmt = lambda r: "  ".join(c.ljust(widths[i]) for i, c in enumerate(r))
    return "\n".join([fmt(head), fmt(["-" * w for w in widths])] + [fmt(r) for r in rows])


def compare(old: dict, new: dict) -> tuple[str, bool]:
    """Diff two saved result sets. Returns (text, regressed)."""
    lines, regressed = [], False
    for ds, modes in new["results"].items():
        for mode, body in modes.items():
            prev = old["results"].get(ds, {}).get(mode)
            if prev is None:
                lines.append(f"{ds} / {mode}: not in the saved baseline")
                continue
            lines.append(f"{ds} / {mode}")
            start = len(lines)
            for path, (label, higher) in METRICS.items():
                a, b = _get(prev["metrics"], path), _get(body["metrics"], path)
                if a == b or higher is None:
                    continue
                worse = (b < a) if higher else (b > a)
                regressed |= worse
                lines.append(f"  {'WORSE ' if worse else 'better'}  {label}: {a} -> {b}")
            if len(lines) == start:
                lines.append("  no change")
    return "\n".join(lines), regressed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.eval", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", choices=[*DATASET_DIRS, "all"], default="all")
    ap.add_argument("--llm", action="store_true", help="also score rules + Ollama model (slow, needs Ollama)")
    ap.add_argument("--model", default=None)
    ap.add_argument("--save", action="store_true", help="write the results to src/eval/baselines/<label>.json")
    ap.add_argument("--label", default="baseline")
    ap.add_argument("--compare", metavar="FILE", help="diff against a saved results file; exit 1 if anything got worse")
    a = ap.parse_args(argv)

    problems = freeze.verify()
    if problems:
        print("Refusing to evaluate: the frozen datasets are not intact.", *problems, sep="\n  ", file=sys.stderr)
        return 2

    names = FROZEN if a.dataset == "all" else [a.dataset]
    results = {}
    for n in names:
        print(f"scoring {n} ...", flush=True)
        results[n] = score_dataset(n, a.llm, a.model)

    print()
    print(table({ds: {m: {"metrics": v["metrics"]} for m, v in modes.items()} for ds, modes in results.items()}))

    manifest = json.loads(freeze.manifest_path().read_text(encoding="utf-8"))
    payload = {
        "label": a.label,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": _git_commit(),
        "frozen_hashes": {k: v["files"] for k, v in manifest["datasets"].items()},
        "results": {ds: {m: {"metrics": v["metrics"], "detail": {
            "by_language": v["detail"]["by_language"],
            "per_gang": v["detail"]["per_gang"],
            "misclassified": v["detail"]["misclassified"],
        }} for m, v in modes.items()} for ds, modes in results.items()},
    }
    code = 0
    if a.compare:
        old = json.loads(Path(a.compare).read_text(encoding="utf-8"))
        text, regressed = compare(old, payload)
        print("\ncompared with", a.compare)
        print(text)
        code = 1 if regressed else 0
    if a.save:
        BASELINE_DIR.mkdir(parents=True, exist_ok=True)
        out = BASELINE_DIR / f"{a.label}.json"
        out.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"\nsaved {out}")
    return code


if __name__ == "__main__":
    sys.exit(main())
