"""engine/run.py — one engine run: workset -> MO -> link -> decisions -> clusters
-> signatures -> analytics, saved as a new insert-only version.

The snapshot it stores is the single read model for the API, the LLM runner and
eval harness, so all three always see the same run.
"""
import collections

from src.engine.analytics import analytics, narrate
from src.engine.cluster import build_clusters, signatures
from src.engine.config import ENGINE_VERSION, W, STRONG, REVIEW
from src.engine.link import apply_decisions, excluded_identifiers, link
from src.engine.mo import mo_similarity
from src.engine.workset import build_workset
from src.store import db


def _fir_view(f: dict, where: dict) -> dict:
    return {
        "id": f["id"], "district": f["district"], "station": f["station"],
        "date": f["occurred"][:10], "occurred": f["occurred"], "reported": f["reported"],
        "delay_h": f["delay_h"], "sections": f["sections"], "place": f["place"],
        "crime_type": f["crime_type"], "ct_conf": f["ct_conf"], "ct_source": f.get("ct_source"), "language": f["language"],
        "accused": f["accused"], "victim": f["victim"],
        "property": f["property"], "loss": f["property"].get("value_inr"),
        "narrative": f["narrative"], "evidence": f["evidence"], "mo_slots": f["mo_slots"],
        "identifiers": {k: f["x"][k] for k in ("phones", "upis", "vehicle_regs", "vehicle_last4", "vehicle_desc")},
        "extraction_stage": f["extraction_stage"], "status": f["status"],
        "cluster": where.get(f["id"], (None, None))[1],
        "cluster_key": where.get(f["id"], (None, None))[0],
    }


def _score_with_link_model(firs, pairs, sim, links, clusters) -> None:
    """Attach the trained link model's probability (and its top reasons) to every
    link and suggestion. The model ranks and explains; it never creates a link."""
    from src.engine import ml
    model = ml.load_link_model()
    if model is None:
        return
    idx = {f["id"]: f for f in firs}

    def score(a, b):
        hard = {k: v for k, v in (pairs.get(tuple(sorted((a, b)))) or {}).items() if k in ml.EVIDENCE}
        x = ml.pair_features(idx[a], idx[b], hard, sim)
        return round(model.prob(x), 3), model.explain(x)

    for lnk in links:
        lnk["ml_prob"], lnk["ml_why"] = score(lnk["a"], lnk["b"])
    for cl in clusters:
        for s in cl["suggested"]:
            s["ml_prob"], s["ml_why"] = score(s["fir"], s["closest"])


def run_engine(conn, actor: str = ENGINE_VERSION) -> dict:
    firs = build_workset(conn)
    if not firs:
        raise RuntimeError("No FIRs in the store. Run the loader first.")
    idx = {f["id"]: f for f in firs}
    decisions = db.latest_decisions(conn)

    sim = mo_similarity(firs)
    excluded = excluded_identifiers(decisions)
    pairs, hubs = link(firs, sim, set(excluded))
    links, suppressed = apply_decisions(pairs, decisions, set(idx))

    rejected_sugg = set()
    for (etype, eid), d in decisions.items():
        if etype == "suggestion" and d["decision"] == "rejected":
            anchor, _, fid = eid.partition("|")
            rejected_sugg.add((anchor, fid))

    _score_with_link_model(firs, pairs, sim, links, [])        # before clustering: edges copy link data
    clusters = build_clusters(firs, links, sim, rejected_sugg)
    _score_with_link_model(firs, pairs, sim, [], clusters)     # suggestions exist only after clustering
    offenders = [o for c in clusters for o in signatures(c, idx, set(excluded))]
    offenders.sort(key=lambda o: (-o["fir_count"], -len(o["districts"]), o["last_seen"]))

    months, stations = analytics(firs)
    where = {n: (c["key"], c["label"]) for c in clusters for n in c["members"]}
    for s in stations:
        s["clustered_firs"] = sum(1 for f in firs if f["station"] == s["station"]
                                  and f["district"] == s["district"] and f["id"] in where)
        s["summary"] = narrate(s)
        s["summary_source"] = "template"

    def cluster_view(c):
        m = sorted(c["members"], key=lambda n: idx[n]["occurred"])
        return {
            "key": c["key"], "label": c["label"], "crime_type": c["crime_type"], "size": len(m),
            "districts": sorted({idx[n]["district"] for n in m}),
            "stations": sorted({idx[n]["station"] for n in m}),
            "first": idx[m[0]]["occurred"][:10], "last": idx[m[-1]]["occurred"][:10],
            "strength": round(sum(e["score"] for e in c["edges"]) / len(c["edges"]), 2),
            "loss_inr": sum(idx[n]["property"].get("value_inr") or 0 for n in m),
            "firs": m,
            "edges": [{"a": e["a"], "b": e["b"], "score": e["score"], "tier": e["tier"], "evidence": e["evidence"], "ml_prob": e.get("ml_prob"), "ml_why": e.get("ml_why")}
                      for e in c["edges"]],
            "suggested": c["suggested"],
            "victims": [{"fir": n, "name": idx[n]["victim"]["name"], "age": idx[n]["victim"]["age"],
                         "gender": idx[n]["victim"]["gender"], "occupation": idx[n]["victim"]["occupation"],
                         "district": idx[n]["district"], "station": idx[n]["station"],
                         "date": idx[n]["occurred"][:10], "loss": idx[n]["property"].get("value_inr")} for n in m],
        }

    cl_out = [cluster_view(c) for c in clusters]
    link_counts = {
        "total": len(links),
        "strong": sum(l["score"] >= STRONG for l in links),
        "review": sum(REVIEW <= l["score"] < STRONG for l in links),
        "weak": sum(l["score"] < REVIEW for l in links),
    }
    stage_counts = dict(collections.Counter(f["extraction_stage"] for f in firs))

    snapshot = {
        "n_firs": len(firs),
        "months": months,
        "weights": W,
        "thresholds": {"strong": STRONG, "review": REVIEW},
        "links": links,
        "suppressed_links": suppressed,
        "link_counts": link_counts,
        "hubs": sorted(list(h) for h in hubs),
        "excluded_identifiers": [
            {"kind": k[:-1], "value": v, "analyst": d["analyst"], "reason": d["reason"],
             "firs": sorted(f["id"] for f in firs if v in f["x"][k])}
            for (k, v), d in sorted(excluded.items())],
        "clusters": cl_out,
        "offenders": offenders,
        "stations": stations,
        "crime_counts": dict(collections.Counter(f["crime_type"] for f in firs).most_common()),
        "extraction_stages": stage_counts,
        "firs": [_fir_view(f, where) for f in firs],
    }
    summary = {
        "clusters": len(cl_out), "offenders": len(offenders), "links": link_counts,
        "suggestions": sum(len(c["suggested"]) for c in cl_out),
        "clustered_firs": len(where), "extraction_stages": stage_counts,
        "decisions_applied": len(decisions),
    }

    version = db.next_run_version(conn)
    db.save_run(conn, version, ENGINE_VERSION, snapshot, summary)
    db.audit(conn, "run_engine", f"v{version}", True, summary, actor)
    snapshot.update(version=version, summary=summary)
    return snapshot
