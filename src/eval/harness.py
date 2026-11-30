"""eval/harness.py — score an engine run against the sealed answer key.

This is the ONLY module allowed to open data/answer_key/ (Rule 1).

    python -m src.eval.harness            # score the latest run in the store

Only aggregate metrics are written back to the store (eval_runs), so the
dashboard can show scores without ever seeing which FIR belongs to which gang.
"""
import collections
import csv
import itertools
import json
import sys
from pathlib import Path

from src import settings
from src.store import db


def load_answer_key(data_dir: Path | None = None):
    key = Path(data_dir or settings.data_dir()) / "answer_key"
    gt = {r["fir_id"]: r for r in csv.DictReader(open(key / "ground_truth.csv", encoding="utf-8"))}
    gangs = json.loads((key / "gang_profiles.json").read_text(encoding="utf-8"))
    return gt, gangs


def evaluate(snapshot: dict, data_dir: Path | None = None) -> dict:
    gt, gangs = load_answer_key(data_dir)
    firs = snapshot["firs"]
    clusters = [{**c, "members": set(c["firs"])} for c in snapshot["clusters"]]
    offenders = snapshot["offenders"]
    ids = [f["id"] for f in firs if f["id"] in gt]
    unscored = [f["id"] for f in firs if f["id"] not in gt]

    ct_ok = sum(f["crime_type"] == gt[f["id"]]["crime_type"] for f in firs if f["id"] in gt)
    lang = collections.defaultdict(lambda: [0, 0])
    for f in firs:
        if f["id"] in gt:
            lang[f["language"]][0] += f["crime_type"] == gt[f["id"]]["crime_type"]
            lang[f["language"]][1] += 1

    def pairwise(label):
        tp = fp = fn = 0
        for a, b in itertools.combinations(ids, 2):
            t = gt[a]["group_id"] != "NONE" and gt[a]["group_id"] == gt[b]["group_id"]
            p = a in label and b in label and label[a] == label[b]
            tp += t and p
            fp += (not t) and p
            fn += t and not p
        pr = tp / (tp + fp) if tp + fp else 0
        rc = tp / (tp + fn) if tp + fn else 0
        return {"precision": round(pr, 3), "recall": round(rc, 3),
                "f1": round(2 * pr * rc / (pr + rc), 3) if pr + rc else 0}

    auto = {n: c["label"] for c in clusters for n in c["members"]}
    withs = dict(auto)
    withs.update({s["fir"]: c["label"] for c in clusters for s in c["suggested"]})

    def majority(c):
        return collections.Counter(gt[n]["group_id"] for n in c["firs"] if n in gt).most_common(1)[0][0]

    sug_ok = sum(1 for c in clusters for s in c["suggested"] if s["fir"] in gt and gt[s["fir"]]["group_id"] == majority(c) != "NONE")
    sug_total = sum(len(c["suggested"]) for c in clusters)

    per_gang = []
    for g in gangs:
        mem = {i for i in ids if gt[i]["group_id"] == g["group_id"]}
        best = max(clusters, key=lambda c: len(mem & c["members"]), default=None)
        ov = len(mem & best["members"]) if best else 0
        sugg = {s["fir"] for s in best["suggested"]} if best else set()
        want = (g["phones"] + [u.lower() for u in g["upis"]] + [m["name"] for m in g["members"]]
                + ([g["vehicle_last4"]] if g.get("vehicle_last4") else []))
        found = [w for w in want if any(w.lower() in o["value"].lower() for o in offenders if set(o["firs"]) & mem)]
        per_gang.append({
            "group_id": g["group_id"], "crime": g["crime"], "size": len(mem),
            "cluster": best["label"] if ov else None, "linked": ov,
            "linked_plus_suggested": ov + len(mem & sugg),
            "impure": len(best["members"] - mem) if ov else 0,
            "signals_found": len(found), "signals_total": len(want),
            "missing_signals": [w for w in want if w not in found],
        })

    return {
        "run_version": snapshot.get("version"),
        "n": len(ids), "unscored": len(unscored),
        "crime_type_accuracy": round(ct_ok / len(ids), 3) if ids else 0, "crime_type_correct": ct_ok,
        "by_language": {k: round(v[0] / v[1], 3) for k, v in lang.items()},
        "misclassified": [{"fir": f["id"], "true": gt[f["id"]]["crime_type"], "pred": f["crime_type"]}
                          for f in firs if f["id"] in gt and f["crime_type"] != gt[f["id"]]["crime_type"]],
        "auto": pairwise(auto), "with_suggestions": pairwise(withs),
        "suggestions_correct": sug_ok, "suggestions_total": sug_total,
        "none_in_clusters": sum(1 for n in auto if n in gt and gt[n]["group_id"] == "NONE"),
        "gang_firs_total": sum(1 for i in ids if gt[i]["group_id"] != "NONE"),
        "gang_firs_linked": sum(1 for n in auto if n in gt and gt[n]["group_id"] != "NONE"),
        "gangs_total": len(gangs),
        "gangs_recovered": sum(1 for g in per_gang if g["cluster"] and g["impure"] == 0),
        "per_gang": per_gang,
    }


AGGREGATE_KEYS = ["run_version", "n", "crime_type_accuracy", "crime_type_correct", "by_language", "auto",
                  "with_suggestions", "suggestions_correct", "suggestions_total", "none_in_clusters",
                  "gang_firs_total", "gang_firs_linked", "gangs_total", "gangs_recovered"]


def aggregate(ev: dict) -> dict:
    return {k: ev[k] for k in AGGREGATE_KEYS}


def report(ev: dict, snapshot: dict) -> str:
    lc = snapshot["link_counts"]
    lines = [
        f"run v{ev['run_version']}: clusters={len(snapshot['clusters'])} offenders={len(snapshot['offenders'])} links={lc}",
        f"crime_type={ev['crime_type_accuracy']} auto={ev['auto']} with_sugg={ev['with_suggestions']}",
        f"suggestions {ev['suggestions_correct']}/{ev['suggestions_total']}  none_in_clusters={ev['none_in_clusters']}"
        f"  gang firs linked {ev['gang_firs_linked']}/{ev['gang_firs_total']}"
        f"  gangs recovered {ev['gangs_recovered']}/{ev['gangs_total']}",
    ]
    for g in ev["per_gang"]:
        lines.append("  " + str({k: g[k] for k in ("group_id", "size", "cluster", "linked",
                                                   "linked_plus_suggested", "impure", "signals_found", "signals_total")}))
    return "\n".join(lines)


def main() -> int:
    conn = db.init_db(settings.db_path())
    snap = db.latest_run(conn)
    if snap is None:
        print("No engine run in the store. Run `python -m src.pipeline` first.", file=sys.stderr)
        return 1
    ev = evaluate(snap)
    db.save_eval(conn, snap["version"], aggregate(ev))
    print(report(ev, snap))
    return 0


if __name__ == "__main__":
    sys.exit(main())
