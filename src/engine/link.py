"""engine/link.py — FIR-pair linking with noisy-OR evidence combination.

Rule 2: only accused with a known name are blocked on.
Rule 3: MO similarity is added only to pairs that already have hard evidence.
Hubs:   phones / UPI IDs seen across >= HUB_MIN_TYPES crime types count at 0.3x.
Names:  two accused with the same name but clearly different fathers are two
        people: the name is not evidence (unless a recorded alias also matches).
Shared: identifiers an investigator marked as not the accused's (a shop's UPI
        ID, a helpline, a reused number) are ignored entirely.
Theft:  vehicle_reg is skipped when either FIR is vehicle_theft (the plate is
        the victim's stolen vehicle, not an accused asset).

Investigator decisions are applied afterwards by apply_decisions():
  - a rejected link is removed (kept in `suppressed` so the UI can show it)
  - a confirmed link or confirmed suggestion gets an 'analyst_confirmed'
    feature, which is a person's decision, never MO wording.
"""
import collections
import itertools
import math
import re

from rapidfuzz import fuzz

from src.engine.config import (ATTACH_MO_MIN, FATHER_DIFFERENT, FATHER_SAME, HUB_FACTOR, HUB_MIN_TYPES,
                               W, tier)


def person_key(name: str) -> str:
    return re.sub(r"[^a-z ]", "", name.lower()).strip()


def compare_accused(a: dict, b: dict) -> str | None:
    """How far two same-named accused are the same person:
    'strong' (father or alias agrees), 'name' (nothing else to go on), None (fathers differ)."""
    fa, fb = person_key(a["father"] or ""), person_key(b["father"] or "")
    father = fuzz.ratio(fa, fb) if fa and fb else None
    alias = bool(a["alias"] and b["alias"] and fuzz.ratio(a["alias"].lower(), b["alias"].lower()) >= 85)
    if alias or (father is not None and father >= FATHER_SAME):
        return "strong"
    if father is not None and father < FATHER_DIFFERENT:
        return None
    return "name"


def excluded_identifiers(decisions: dict) -> dict:
    """{('phones'|'upis', value): decision row} for identifiers currently marked as not the accused's."""
    out = {}
    for (etype, eid), d in decisions.items():
        kind, _, value = eid.partition("|")
        if etype == "identifier" and d["decision"] == "rejected" and kind in ("phone", "upi"):
            out[(kind + "s", value)] = d
    return out


def _score(feats: dict) -> float:
    return round(1 - math.prod(1 - w for w, _ in feats.values()), 3)


def _to_link(a: str, b: str, feats: dict) -> dict:
    s = _score(feats)
    return {
        "a": a, "b": b, "score": s, "tier": tier(s),
        "evidence": [{"feature": k, "weight": round(w, 2), "detail": d} for k, (w, d) in feats.items()],
    }


def link(firs: list[dict], sim: dict, excluded=frozenset()) -> tuple[dict, set]:
    """Return ({(a, b): feats}, hubs). feats maps feature -> (weight, detail).

    excluded: {("phones"|"upis", value)} that must not count as evidence."""
    idx = {f["id"]: f for f in firs}

    id_types = collections.defaultdict(set)
    for f in firs:
        for k in ("phones", "upis"):
            for v in f["x"][k]:
                if (k, v) not in excluded:
                    id_types[(k, v)].add(f["crime_type"])
    hubs = {k for k, v in id_types.items() if len(v) >= HUB_MIN_TYPES}

    blocks = collections.defaultdict(set)
    for f in firs:
        for p in f["x"]["phones"]:
            if ("phones", p) not in excluded:
                blocks[("phone", p)].add(f["id"])
        for u in f["x"]["upis"]:
            if ("upis", u) not in excluded:
                blocks[("upi", u)].add(f["id"])
        for v in f["x"]["vehicle_regs"]:
            blocks[("vehicle_reg", v)].add(f["id"])
        for v in f["x"]["vehicle_last4"]:
            blocks[("vehicle_last4", v)].add(f["id"])
        for a in f["accused"]:
            if a["name"]:  # Rule 2
                blocks[("person", person_key(a["name"]))].add(f["id"])

    pairs: dict[tuple, dict] = {}

    def add(a, b, feat, w, detail):
        pairs.setdefault(tuple(sorted((a, b))), {}).setdefault(feat, (w, detail))

    def accused_named(f, key):
        return next(a for a in f["accused"] if a["name"] and person_key(a["name"]) == key)

    for (kind, val), ids in blocks.items():
        for a, b in itertools.combinations(sorted(ids), 2):
            fa, fb = idx[a], idx[b]
            if kind in ("phone", "upi"):
                hub = (kind + "s", val) in hubs
                label = f"same {'UPI ID' if kind == 'upi' else 'phone'} {val}" + (" (hub, down-weighted)" if hub else "")
                add(a, b, kind, W[kind] * (HUB_FACTOR if hub else 1), label)
            elif kind == "vehicle_reg":
                if "vehicle_theft" in (fa["crime_type"], fb["crime_type"]):
                    continue
                add(a, b, kind, W[kind], f"same vehicle {val}")
            elif kind == "vehicle_last4":
                da, db = fa["x"]["vehicle_desc"], fb["x"]["vehicle_desc"]
                if da and db and fuzz.token_set_ratio(da, db) >= 80:
                    add(a, b, "vehicle_last4_desc", W["vehicle_last4_desc"], f"{da} ending {val}")
                else:
                    add(a, b, "vehicle_last4", W["vehicle_last4"], f"vehicle ending {val}")
            else:
                ca, cb = accused_named(fa, val), accused_named(fb, val)
                match = compare_accused(ca, cb)
                if match is None:
                    continue
                strong = match == "strong"
                feat = "person_strong" if strong else "person_name"
                detail = (f"accused {ca['name']}"
                          + (f", father {ca['father']}" if strong and ca["father"] else "")
                          + ("" if strong else " (name only)"))
                add(a, b, feat, W[feat], detail)

    # Rule 3: MO support only on pairs that already carry hard evidence
    for (a, b), feats in pairs.items():
        if idx[a]["crime_type"] == idx[b]["crime_type"] and sim.get((a, b), 0) >= ATTACH_MO_MIN:
            feats["mo_support"] = (W["mo_support"], f"similar MO wording ({sim[(a, b)]:.2f})")

    return pairs, hubs


def apply_decisions(pairs: dict, decisions: dict, known_ids: set) -> tuple[list[dict], list[dict]]:
    """Apply investigator decisions. Returns (links, suppressed_links)."""
    pairs = {k: dict(v) for k, v in pairs.items()}
    suppressed = []

    for (etype, eid), d in decisions.items():
        if etype not in ("link", "suggestion"):
            continue
        a, _, b = eid.partition("|")
        if a not in known_ids or b not in known_ids or a == b:
            continue
        key = tuple(sorted((a, b)))
        who = f"{d['analyst']}" + (f": {d['reason']}" if d.get("reason") else "")
        if d["decision"] == "confirmed":
            what = "link confirmed" if etype == "link" else "suggestion confirmed"
            pairs.setdefault(key, {})["analyst_confirmed"] = (W["analyst_confirmed"], f"{what} by {who}")
        elif d["decision"] == "rejected" and etype == "link" and key in pairs:
            suppressed.append({**_to_link(*key, pairs.pop(key)), "rejected_by": who})

    return [_to_link(a, b, f) for (a, b), f in sorted(pairs.items())], suppressed
