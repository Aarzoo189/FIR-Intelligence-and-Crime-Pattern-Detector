"""Trained models and review prioritisation."""
import json

import pytest

from src import service
from src.engine import ml
from src.engine.baseline import classify_many


def fir(i, crime="job_scam", district="Agra", station="S", date="2024-08-10"):
    return {"id": f"F{i}", "crime_type": crime, "district": district, "station": station,
            "occurred": date + "T10:00:00", "narrative": "x", "sections": [], "property": {"type": "cash"}}


# ---------------------------------------------------------------- pair features

def test_pair_features_hard_and_mo_only():
    a, b = fir(1), fir(2, district="Lucknow", date="2024-09-10")
    hard = ml.pair_features(a, b, {"phone": (0.9, "same phone 9000011111")}, {("F1", "F2"): 0.6})
    assert hard["phone"] == 1 and hard["evidence_count"] == 1 and hard["mo_sim"] == 0.6
    assert hard["same_district"] == 0 and 0 < hard["days_apart_scaled"] < 1
    soft = ml.pair_features(a, b, None, {})
    assert soft["evidence_count"] == 0 and soft["mo_sim"] == 0
    hub = ml.pair_features(a, b, {"phone": (0.27, "same phone 9 (hub, down-weighted)")}, {})
    assert hub["hub_identifier"] == 1
    other_type = ml.pair_features(a, fir(3, crime="house_burglary"), None, {("F1", "F3"): 0.9})
    assert other_type["mo_sim"] == 0 and other_type["same_crime_type"] == 0


# ---------------------------------------------------------------- link model

@pytest.fixture()
def model():
    m = ml.load_link_model()
    if m is None:
        pytest.skip("no trained link model; run python -m src.eval.train_models")
    return m


def test_link_model_behaves_sensibly(model):
    a, b = fir(1), fir(2)
    sim = {("F1", "F2"): 0.7}
    p_phone = model.prob(ml.pair_features(a, b, {"phone": (0.9, "")}, sim))
    p_none = model.prob(ml.pair_features(a, b, None, sim))
    far = fir(3, date="2025-06-10")
    p_far = model.prob(ml.pair_features(a, far, None, {("F1", "F3"): 0.7}))
    assert 0 <= p_far < p_none < p_phone <= 1


def test_link_model_explanations_follow_direction(model):
    a, b = fir(1), fir(2, date="2024-08-11")
    why = model.explain(ml.pair_features(a, b, None, {("F1", "F2"): 0.9}), top=5)
    labels = [w["label"] for w in why]
    assert "close together in time" in labels and "far apart in time" not in labels
    assert all(set(w) == {"feature", "label", "effect"} for w in why)


def test_saved_model_beats_handset_scores_on_heldout(model):
    m = model.spec["metrics"]["heldout_all_pairs"]
    assert m["auc_model"] > m["auc_handset"]
    assert model.spec["trained_on"].startswith("development set")


# ---------------------------------------------------------------- crime classifier

def test_classify_many_modes(monkeypatch):
    f = {"sections": ["BNS 304(2)"], "property": {"type": "gold chain"},
         "narrative": "Two men on a motorcycle snatched the gold chain from the complainant's neck near the market."}
    monkeypatch.setenv("FIR_INTEL_CRIME_CLASSIFIER", "rules")
    assert classify_many([f])[0][2] == "rules"
    if ml.load_crime_classifier() is None:
        pytest.skip("no trained crime classifier")
    monkeypatch.setenv("FIR_INTEL_CRIME_CLASSIFIER", "ml")
    ct, conf, source = classify_many([f])[0]
    assert (ct, source) == ("chain_snatching", "ml_classifier") and 0 < conf <= 1
    assert classify_many([]) == []


def test_ml_mode_keeps_the_precision_guarantee(ml_db):
    """With the trained classifier, linking still pulls no unrelated FIR into a gang."""
    if ml.load_crime_classifier() is None:
        pytest.skip("no trained crime classifier")
    _, out = ml_db
    ev = out["eval"]
    assert ev["none_in_clusters"] == 0 and ev["auto"]["precision"] == 1.0 and ev["gangs_recovered"] == 10
    sources = {f.get("ct_source") for f in out["snapshot"]["firs"]}
    assert sources == {"ml_classifier"}


# ---------------------------------------------------------------- prioritisation

def test_review_items_are_ranked_and_explained(fresh_db):
    conn, _ = fresh_db
    q = service.review_queue(conn)
    items = q["items"]
    assert len(items) == len(q["links"]) + len(q["suggestions"]) > 0
    pr = [it["priority"] for it in items]
    assert pr == sorted(pr, reverse=True) and all(0 <= p <= 100 for p in pr)
    assert all(len(it["priority_why"]) == 3 for it in items)
    assert sum(q["priority_weights"].values()) == 100
    if ml.load_link_model():
        assert all(it.get("ml_prob") is not None for it in items)
        assert all(it.get("ml_why") for it in items)


def test_priority_factors():
    ctx = {"latest": __import__("datetime").date(2025, 6, 30), "max_loss": 1_000_000}
    gang = {"loss_inr": 1_000_000, "size": 10, "districts": ["A", "B", "C"], "last": "2025-06-30"}
    small = {"loss_inr": 10_000, "size": 2, "districts": ["A"], "last": "2024-07-01"}
    hi = service._priority(0.95, gang, [], ctx)
    lo = service._priority(0.20, small, [], ctx)
    assert hi["priority"] > 90 and lo["priority"] < 35
    assert "95% likely same gang" in hi["priority_why"]
    # a suggested FIR adds its loss and district to the gang it would join
    plus = service._priority(0.5, small, [{"loss": 500_000, "district": "Z", "date": "2025-06-30"}], ctx)
    base = service._priority(0.5, small, [], ctx)
    assert plus["priority_parts"]["money"] > base["priority_parts"]["money"]
    assert plus["priority_parts"]["spread"] > base["priority_parts"]["spread"]
    assert plus["priority_parts"]["recency"] > base["priority_parts"]["recency"]


def test_overview_top_review(fresh_db):
    conn, _ = fresh_db
    o = service.overview(conn)
    top = o["top_review"]
    assert 0 < len(top) <= 5 and [t["priority"] for t in top] == sorted((t["priority"] for t in top), reverse=True)
    assert "link_model" in o["models"] and "crime_classifier" in o["models"]


def test_model_files_are_json_and_joblib():
    if ml.LINK_MODEL.is_file():
        spec = json.loads(ml.LINK_MODEL.read_text(encoding="utf-8"))
        assert len(spec["coef"]) == len(spec["features"]) == len(ml.FEATURES)
