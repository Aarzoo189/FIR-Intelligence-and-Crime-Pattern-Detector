"""engine/ml.py — the trained models the engine uses at run time.

Training lives in src/eval/train_models.py (it needs the answer key, Rule 1).
This module only loads the saved model files and applies them.

Link model
    Logistic regression over pair features (below). Output: probability that
    two FIRs belong to the same gang. Used to rank and explain review items.
    Linking itself still requires hard evidence (Rule 3); the model never
    creates a link.

Crime classifier
    TF-IDF (character n-grams) + logistic regression over narrative,
    sections and property. A fast alternative to the keyword rules.
"""
import json
import math
from datetime import datetime
from functools import lru_cache
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parent / "models"
LINK_MODEL = MODELS_DIR / "link_model.json"
CRIME_MODEL = MODELS_DIR / "crime_classifier.joblib"

# Machine evidence features that come from engine.link (presence 0/1).
EVIDENCE = ["phone", "upi", "vehicle_reg", "person_strong", "person_name", "vehicle_last4_desc", "vehicle_last4"]

FEATURES = EVIDENCE + ["hub_identifier", "mo_sim", "same_crime_type", "same_district", "same_station",
                       "days_apart_scaled", "evidence_count"]

LABELS = {
    "phone": "same phone", "upi": "same UPI ID", "vehicle_reg": "same vehicle registration",
    "person_strong": "same accused + father/alias", "person_name": "same accused name",
    "vehicle_last4_desc": "same plate fragment + vehicle", "vehicle_last4": "same plate fragment",
    "hub_identifier": "identifier shared across crime types", "mo_sim": "similar MO wording",
    "same_crime_type": "same crime type", "same_district": "same district", "same_station": "same station",
    "days_apart_scaled": "far apart in time", "evidence_count": "several kinds of evidence",
}


def pair_features(fa: dict, fb: dict, feats: dict | None, sim: dict) -> dict:
    """Features for one FIR pair.

    feats: the pair's evidence from engine.link ({feature: (weight, detail)}) or None
    when the pair shares no hard evidence (MO-only candidates, e.g. suggestions).
    """
    feats = feats or {}
    ev = {k: 1.0 if k in feats else 0.0 for k in EVIDENCE}
    same_type = fa["crime_type"] == fb["crime_type"]
    da = datetime.fromisoformat(fa["occurred"])
    dbb = datetime.fromisoformat(fb["occurred"])
    days = abs((da - dbb).days)
    return {
        **ev,
        "hub_identifier": 1.0 if any("hub" in str(d) for _, d in feats.values()) else 0.0,
        "mo_sim": float(sim.get((fa["id"], fb["id"]), 0.0)) if same_type else 0.0,
        "same_crime_type": 1.0 if same_type else 0.0,
        "same_district": 1.0 if fa["district"] == fb["district"] else 0.0,
        "same_station": 1.0 if (fa["district"], fa["station"]) == (fb["district"], fb["station"]) else 0.0,
        "days_apart_scaled": min(math.log1p(days) / math.log1p(365), 1.5),
        "evidence_count": float(sum(ev.values())),
    }


class LinkModel:
    def __init__(self, spec: dict):
        self.features = spec["features"]
        self.coef = dict(zip(self.features, spec["coef"]))
        self.intercept = spec["intercept"]
        self.mean = dict(zip(self.features, spec["mean"]))
        self.scale = dict(zip(self.features, spec["scale"]))
        self.spec = spec

    def _z(self, x: dict) -> dict:
        return {f: (x.get(f, 0.0) - self.mean[f]) / (self.scale[f] or 1.0) for f in self.features}

    def prob(self, x: dict) -> float:
        z = self._z(x)
        logit = self.intercept + sum(self.coef[f] * z[f] for f in self.features)
        return 1 / (1 + math.exp(-max(min(logit, 40), -40)))

    def explain(self, x: dict, top: int = 3) -> list[dict]:
        """Features that pushed this pair's probability up or down most."""
        z = self._z(x)
        contrib = [(f, self.coef[f] * z[f]) for f in self.features if x.get(f, 0.0) or f in DIRECTIONAL]
        contrib = [(f, c) for f, c in contrib if abs(c) >= 0.05]
        contrib.sort(key=lambda t: -abs(t[1]))
        return [{"feature": f, "label": _label(f, c), "effect": round(c, 2)} for f, c in contrib[:top]]


# Continuous features: the wording depends on which way they pushed the probability.
DIRECTIONAL = {
    "days_apart_scaled": ("close together in time", "far apart in time"),
    "mo_sim": ("similar MO wording", "different MO wording"),
    "evidence_count": ("several kinds of evidence", "little hard evidence"),
}


def _label(feature: str, effect: float) -> str:
    if feature in DIRECTIONAL:
        up, down = DIRECTIONAL[feature]
        # days_apart has a negative weight: a positive effect means the FIRs are close in time
        return up if effect > 0 else down
    return LABELS.get(feature, feature)


@lru_cache(maxsize=1)
def load_link_model() -> LinkModel | None:
    if not LINK_MODEL.is_file():
        return None
    return LinkModel(json.loads(LINK_MODEL.read_text(encoding="utf-8")))


def crime_text(f: dict) -> str:
    """The text the crime classifier reads: sections, property and narrative."""
    return " ".join([" ".join(f.get("sections") or []), (f.get("property") or {}).get("type") or "", f["narrative"]])


@lru_cache(maxsize=1)
def load_crime_classifier():
    if not CRIME_MODEL.is_file():
        return None
    import joblib
    return joblib.load(CRIME_MODEL)


def model_info() -> dict:
    lm = load_link_model()
    out = {"link_model": None, "crime_classifier": CRIME_MODEL.is_file()}
    if lm:
        out["link_model"] = {
            "trained_on": lm.spec.get("trained_on"), "metrics": lm.spec.get("metrics"),
            "weights": sorted(({"feature": f, "label": LABELS.get(f, f), "coef": round(c, 3)}
                               for f, c in lm.coef.items()), key=lambda d: -abs(d["coef"])),
        }
    return out
