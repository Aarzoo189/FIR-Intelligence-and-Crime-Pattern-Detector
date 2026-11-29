"""eval/train_models.py — train the link model and crime classifier, test on held-out.

    python -m src.eval.train_models

Lives in eval/ because training needs labels from the answer keys (Rule 1).
Writes the trained models to src/engine/models/, which the engine loads.

Protocol (fixed before looking at held-out results):
  - train on the development set only (200 FIRs)
  - evaluate once on the held-out set (124 FIRs, never used for training)
  - no hyper-parameter search; settings below are standard defaults
  - both sets use the rule-baseline extraction, so results do not depend on Ollama

Link model
  candidate pairs = every pair that shares hard evidence (engine.link)
                  + every same-crime-type pair with MO similarity >= MO_CANDIDATE
                    (these are what review suggestions look like)
  label = both FIRs belong to the same planted gang
  baseline to beat = the hand-set noisy-OR score (or 0.3 x MO similarity for
                     pairs with no hard evidence)

Crime classifier
  TF-IDF character n-grams over sections + property + narrative,
  logistic regression; compared with the keyword rules.
"""
import collections
import csv
import itertools
import json
import math
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from src import settings
from src.engine import ml
from src.engine.baseline import classify
from src.engine.link import link
from src.engine.mo import mo_similarity
from src.engine.workset import build_workset
from src.store import db

MO_CANDIDATE = 0.20
DEV_DIR = settings.data_dir()
HELDOUT_DIR = settings.data_dir() / "heldout"


def _labels(data_dir: Path) -> dict:
    rows = csv.DictReader(open(Path(data_dir) / "answer_key" / "ground_truth.csv", encoding="utf-8"))
    return {r["fir_id"]: r for r in rows}


def _workset(firs_path: Path, tmp: Path, name: str) -> list[dict]:
    from src.pipeline import run
    path = tmp / f"{name}.db"
    run(db_path=path, firs_path=firs_path, do_eval=False, quiet=True)
    conn = db.init_db(path)
    firs = build_workset(conn)
    conn.close()
    return firs


def candidate_pairs(firs: list[dict]):
    """Yield (a, b, features, baseline_score) for every candidate pair."""
    sim = mo_similarity(firs)
    pairs, _hubs = link(firs, sim)
    idx = {f["id"]: f for f in firs}
    seen = set()
    for (a, b), feats in pairs.items():
        hard = {k: v for k, v in feats.items() if k in ml.EVIDENCE}
        if not hard:
            continue
        seen.add((a, b))
        base = 1 - math.prod(1 - w for w, _ in feats.values())
        yield a, b, ml.pair_features(idx[a], idx[b], hard, sim), base
    by_type = collections.defaultdict(list)
    for f in firs:
        by_type[f["crime_type"]].append(f["id"])
    for ids in by_type.values():
        for a, b in itertools.combinations(sorted(ids), 2):
            if (a, b) in seen or sim.get((a, b), 0) < MO_CANDIDATE:
                continue
            yield a, b, ml.pair_features(idx[a], idx[b], None, sim), 0.3 * sim[(a, b)]


def pair_dataset(firs, gt):
    X, y, base, hard = [], [], [], []
    for a, b, feats, s in candidate_pairs(firs):
        X.append([feats[k] for k in ml.FEATURES])
        ga, gb = gt[a]["group_id"], gt[b]["group_id"]
        y.append(int(ga != "NONE" and ga == gb))
        base.append(s)
        hard.append(feats["evidence_count"] > 0)
    return np.array(X), np.array(y), np.array(base), np.array(hard)


def precision_at(scores, y, k):
    k = min(k, len(y))
    top = np.argsort(-scores, kind="stable")[:k]
    return float(y[top].mean()) if k else 0.0


def train_link_model(dev, held):
    Xd, yd, _, _ = dev
    Xh, yh, bh, hh = held
    model = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, class_weight="balanced", max_iter=2000))
    model.fit(Xd, yd)
    ph = model.predict_proba(Xh)[:, 1]
    mo_only = ~hh
    metrics = {
        "dev_pairs": int(len(yd)), "dev_positive": int(yd.sum()),
        "heldout_pairs": int(len(yh)), "heldout_positive": int(yh.sum()),
        "heldout_all_pairs": {
            "auc_model": round(roc_auc_score(yh, ph), 3), "auc_handset": round(roc_auc_score(yh, bh), 3),
            "ap_model": round(average_precision_score(yh, ph), 3), "ap_handset": round(average_precision_score(yh, bh), 3),
        },
    }
    if mo_only.sum() and 0 < yh[mo_only].sum() < mo_only.sum():
        k = int(min(10, mo_only.sum()))
        metrics["heldout_no_hard_evidence_pairs"] = {
            "pairs": int(mo_only.sum()), "positive": int(yh[mo_only].sum()),
            "auc_model": round(roc_auc_score(yh[mo_only], ph[mo_only]), 3),
            "auc_mo_similarity": round(roc_auc_score(yh[mo_only], bh[mo_only]), 3),
            f"precision_top{k}_model": round(precision_at(ph[mo_only], yh[mo_only], k), 3),
            f"precision_top{k}_mo_similarity": round(precision_at(bh[mo_only], yh[mo_only], k), 3),
        }
    scaler, lr = model.named_steps["standardscaler"], model.named_steps["logisticregression"]
    spec = {
        "type": "logistic_regression", "features": ml.FEATURES,
        "coef": [float(c) for c in lr.coef_[0]], "intercept": float(lr.intercept_[0]),
        "mean": [float(m) for m in scaler.mean_], "scale": [float(s) for s in scaler.scale_],
        "trained_on": "development set (200 FIRs, rule-baseline extraction)",
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "settings": {"C": 1.0, "class_weight": "balanced", "mo_candidate_threshold": MO_CANDIDATE},
        "metrics": metrics,
    }
    return spec


def train_crime_classifier(dev_firs, dev_gt, held_firs, held_gt):
    model = make_pipeline(TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True),
                          LogisticRegression(C=10.0, max_iter=3000))
    model.fit([ml.crime_text(f) for f in dev_firs], [dev_gt[f["id"]]["crime_type"] for f in dev_firs])
    pred = model.predict([ml.crime_text(f) for f in held_firs])
    truth = [held_gt[f["id"]]["crime_type"] for f in held_firs]
    rules = [classify(f)[0] for f in held_firs]
    by_lang = collections.defaultdict(lambda: [0, 0, 0])
    for f, p, r, t in zip(held_firs, pred, rules, truth):
        by_lang[f["language"]][0] += p == t
        by_lang[f["language"]][1] += r == t
        by_lang[f["language"]][2] += 1
    n = len(truth)
    # Control: the same model reading the narrative only (no sections / property),
    # to show how much it relies on the structured fields.
    narr = make_pipeline(TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True),
                         LogisticRegression(C=10.0, max_iter=3000))
    narr.fit([f["narrative"] for f in dev_firs], [dev_gt[f["id"]]["crime_type"] for f in dev_firs])
    narr_pred = narr.predict([f["narrative"] for f in held_firs])
    metrics = {
        "heldout_accuracy_narrative_only": round(sum(p == t for p, t in zip(narr_pred, truth)) / n, 3),
        "heldout_accuracy_classifier": round(sum(p == t for p, t in zip(pred, truth)) / n, 3),
        "heldout_accuracy_rules": round(sum(r == t for r, t in zip(rules, truth)) / n, 3),
        "heldout_correct_classifier": int(sum(p == t for p, t in zip(pred, truth))),
        "heldout_correct_rules": int(sum(r == t for r, t in zip(rules, truth))),
        "n": n,
        "by_language": {k: {"classifier": round(v[0] / v[2], 3), "rules": round(v[1] / v[2], 3), "n": v[2]}
                        for k, v in by_lang.items()},
    }
    return model, metrics


def main() -> int:
    if not (HELDOUT_DIR / "firs.json").exists():
        print("held-out set missing; run `python -m src.eval.generate_heldout` first", file=sys.stderr)
        return 1
    import os
    os.environ["FIR_INTEL_CRIME_CLASSIFIER"] = "rules"   # build both sets independent of any old model
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        dev_firs = _workset(DEV_DIR / "firs.json", tmp, "dev")
        held_firs = _workset(HELDOUT_DIR / "firs.json", tmp, "heldout")
    os.environ.pop("FIR_INTEL_CRIME_CLASSIFIER")
    dev_gt, held_gt = _labels(DEV_DIR), _labels(HELDOUT_DIR)

    # 1. crime classifier (labels from the dev answer key)
    clf, clf_metrics = train_crime_classifier(dev_firs, dev_gt, held_firs, held_gt)
    # 2. the engine will use this classifier's crime types, so the link model learns from them too
    for firs in (dev_firs, held_firs):
        for f, ct in zip(firs, clf.predict([ml.crime_text(f) for f in firs])):
            f["crime_type"] = ct
    spec = train_link_model(pair_dataset(dev_firs, dev_gt), pair_dataset(held_firs, held_gt))
    spec["crime_classifier_metrics"] = clf_metrics

    ml.MODELS_DIR.mkdir(parents=True, exist_ok=True)
    ml.LINK_MODEL.write_text(json.dumps(spec, indent=1), encoding="utf-8")
    joblib.dump(clf, ml.CRIME_MODEL, compress=3)
    ml.load_link_model.cache_clear()
    ml.load_crime_classifier.cache_clear()

    m = spec["metrics"]
    print(f"link model: trained on {m['dev_pairs']} dev pairs ({m['dev_positive']} same-gang), "
          f"tested on {m['heldout_pairs']} held-out pairs ({m['heldout_positive']} same-gang)")
    print("  all candidate pairs:", m["heldout_all_pairs"])
    if "heldout_no_hard_evidence_pairs" in m:
        print("  pairs with no hard evidence:", m["heldout_no_hard_evidence_pairs"])
    print("  learned weights:")
    for w in ml.model_info()["link_model"]["weights"]:
        print(f"    {w['coef']:+.3f}  {w['label']}")
    print("crime classifier:", {k: clf_metrics[k] for k in ("heldout_accuracy_classifier", "heldout_accuracy_narrative_only",
                                                            "heldout_accuracy_rules")},
          "by language:", clf_metrics["by_language"])
    print(f"saved {ml.LINK_MODEL.name} and {ml.CRIME_MODEL.name} to {ml.MODELS_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
