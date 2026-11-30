"""engine/baseline.py — baseline crime-type classification (trained classifier, or keyword rules).

This is the fallback for FIRs the LLM has not (successfully) read. It is used for
testing and the initial baseline seed run. Logic is intentionally kept
identical to the original pipeline.py implementation so the acceptance
numbers remain stable.

Exports
-------
classify(fir) -> (crime_type: str, confidence: float, conflict: bool)
"""
import collections


def classify(fir: dict) -> tuple[str, float, bool]:
    """Classify a normalised FIR dict into one of the taxonomy crime types.

    Parameters
    ----------
    fir : dict
        A normalised FIR dict (as returned by ingest.normalize.normalize_fir).
        Must have keys: 'sections', 'narrative', 'property'.

    Returns
    -------
    crime_type : str    — taxonomy id, e.g. 'cyber_fraud_kyc'
    confidence : float  — share of total votes going to the top type (0.0–1.0)
    conflict   : bool   — True when a second type tied with the top vote count
    """
    s = set(x.upper() for x in fir["sections"])
    t = fir["narrative"].lower()
    p = fir["property"]["type"].lower()

    v: collections.Counter = collections.Counter()

    if "BNS 304(2)" in s or "chain" in p:
        v["chain_snatching"] += 2
    if {"BNS 331(4)", "BNS 305(A)"} & s:
        v["house_burglary"] += 2
    if "atm" in p or "atm card" in t:
        v["atm_card_swap"] += 2
    if s == {"BNS 303(2)"} or any(k in p for k in ["pulsar", "splendor", "activa", "motorcycle", "scooty"]):
        v["vehicle_theft"] += 2
    if "BNS 308(2)" in s or any(k in t for k in ["police", "cbi", "customs", "officer", "arrest", "laundering"]):
        v["fake_police_call"] += 2
    if any(k in t for k in ["job", "task", "telegram", "work from home", "security deposit"]):
        v["job_scam"] += 2
    if any(k in t for k in ["kyc", "anydesk", "bank executive", "reward points", "card block"]):
        v["cyber_fraud_kyc"] += 2

    if not v:
        return "other", 0.0, False

    (top, n), *rest = v.most_common()
    confidence = round(n / sum(v.values()), 2)
    conflict = bool(rest) and rest[0][1] == n
    return top, confidence, conflict


def classifier_mode() -> str:
    """'ml' (default): trained classifier if its model file exists, else rules. 'rules': keyword rules only."""
    import os
    return os.environ.get("FIR_INTEL_CRIME_CLASSIFIER", "ml").strip().lower()


def classify_many(firs: list[dict]) -> list[tuple[str, float, str]]:
    """Crime type for many FIRs at once -> [(crime_type, confidence, source)].

    source is 'ml_classifier' (TF-IDF + logistic regression, trained by
    src/eval/train_models.py) or 'rules' (the keyword rules above).
    """
    if not firs:
        return []
    clf = None
    if classifier_mode() == "ml":
        from src.engine.ml import crime_text, load_crime_classifier
        clf = load_crime_classifier()
    if clf is None:
        return [(ct, conf, "rules") for ct, conf, _ in (classify(f) for f in firs)]
    probs = clf.predict_proba([crime_text(f) for f in firs])
    classes = list(clf.classes_)
    out = []
    for p in probs:
        i = int(p.argmax())
        out.append((classes[i], round(float(p[i]), 2), "ml_classifier"))
    return out
