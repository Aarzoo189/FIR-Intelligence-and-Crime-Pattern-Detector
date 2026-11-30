"""src/service.py — use cases shared by the Ollama runner (src/llm) and the API (dashboard).

Every function takes an open connection and returns JSON-safe data.
Errors are raised as ServiceError with a message meant for the caller.
Every write is audit-logged.

Guardrails live here, not in the transports:
  - every LLM extraction goes through engine.validator before it is stored
  - every LLM station summary goes through engine.summary_check
  - decisions are insert-only and take effect on the next engine run
  - nothing here reads the sealed evaluation files (Rule 1)
"""
import json

from src.engine import validator
from src.engine.config import STRONG, REVIEW, tier
from src.engine.run import run_engine
from src.engine.summary_check import check_summary
from src.ingest.normalize import canon_phone, normalize_fir
from src.settings import data_dir
from src.store import db

LLM_STAGE = "ollama_v1"


class ServiceError(Exception):
    pass


_cache: dict = {}


def snapshot(conn) -> dict:
    row = conn.execute("SELECT version, created_at FROM runs ORDER BY version DESC LIMIT 1").fetchone()
    if row is None:
        raise ServiceError("No engine run yet. Run `python -m src.pipeline` first.")
    dbfile = conn.execute("PRAGMA database_list").fetchone()[2]
    key = (dbfile or id(conn), row[0], row[1])
    if _cache.get("key") != key:
        snap = db.latest_run(conn)
        snap["_fir_idx"] = {f["id"]: f for f in snap["firs"]}
        _cache.update(key=key, snap=snap)
    return _cache["snap"]


def _summaries_applied(conn, snap: dict) -> list[dict]:
    written = db.latest_summaries(conn, snap["version"])
    out = []
    for s in snap["stations"]:
        b = written.get((s["district"], s["station"]))
        out.append({**s, "summary": b["text"], "summary_source": b["produced_by"]} if b else s)
    return out


# ------------------------------------------------------------------ read

def get_reference() -> dict:
    ref = validator.reference()
    schema = json.loads((__import__("pathlib").Path(__file__).parent / "engine" / "extraction_schema.json")
                        .read_text(encoding="utf-8"))
    return {
        "taxonomy": ref["taxonomy"]["crime_types"],
        "mo_schema": ref["mo_schema"]["slots_by_crime_type"],
        "extraction_schema": schema,
        "stoplist": sorted(ref["stoplist"]),
        "rules": [
            "Every MO slot and person needs a 'quote' copied word-for-word from the narrative.",
            "Every phone, UPI ID and vehicle plate must actually appear in the narrative.",
            "Never include a person whose name is unknown (Unknown, अज्ञात, N/A, not known).",
            "Phones: 10 digits starting 6-9, no +91/0. Not the complainant's own number. No helplines.",
            "UPI IDs lowercase. Vehicle registrations uppercase, no spaces.",
        ],
    }


def get_pending_firs(conn, n: int = 10) -> list[dict]:
    n = max(1, min(int(n), 50))
    out = []
    for raw in db.firs_by_status(conn, "awaiting_extraction", n):
        f = normalize_fir(raw)
        out.append({
            "fir_id": f["id"], "district": f["district"], "station": f["station"],
            "date_occurred": raw["date_occurred"], "date_reported": raw["date_reported"],
            "sections": f["sections"], "property": f["property"], "language": f["language"],
            "accused_field": [{"name": a["name"], "alias": a["alias"], "father_name": a["father"],
                               "status": a["status"]} for a in f["accused"]],
            "narrative": f["narrative"],
        })
    return out


def get_fir(conn, fir_id: str) -> dict:
    snap = snapshot(conn)
    f = snap["_fir_idx"].get(fir_id)
    if f is None:
        raise ServiceError(f"FIR {fir_id!r} not found")
    links = [l for l in snap["links"] if fir_id in (l["a"], l["b"])]
    raw = db.get_raw_fir(conn, fir_id)
    return {
        **f,
        "status": raw["_status"] if raw else f["status"],
        "investigating_officer": raw.get("investigating_officer") if raw else None,
        "action_taken": raw.get("action_taken") if raw else None,
        "links": sorted(links, key=lambda l: -l["score"]),
        "extraction_history": db.extraction_history(conn, fir_id),
        "suggested_for": [{"cluster": c["label"], "cluster_key": c["key"], **s}
                          for c in snap["clusters"] for s in c["suggested"] if s["fir"] == fir_id],
    }


def search_firs(conn, district=None, station=None, crime_type=None, date_from=None, date_to=None,
                text=None, cluster=None, limit: int = 50, offset: int = 0) -> dict:
    snap = snapshot(conn)
    t = (text or "").strip().lower()
    rows = []
    for f in snap["firs"]:
        if district and f["district"] != district:
            continue
        if station and f["station"] != station:
            continue
        if crime_type and f["crime_type"] != crime_type:
            continue
        if date_from and f["date"] < date_from:
            continue
        if date_to and f["date"] > date_to:
            continue
        if cluster == "any" and not f["cluster"]:
            continue
        if cluster == "none" and f["cluster"]:
            continue
        if cluster and cluster not in ("any", "none") and cluster not in (f["cluster"], f["cluster_key"]):
            continue
        if t and t not in f["narrative"].lower() and t not in f["id"].lower() and \
                not any(t in v for v in f["identifiers"]["phones"] + f["identifiers"]["upis"]):
            continue
        rows.append(f)
    rows.sort(key=lambda f: f["date"], reverse=True)
    limit = max(1, min(int(limit), 500))
    page = rows[offset: offset + limit]
    return {
        "total": len(rows),
        "items": [{k: f[k] for k in ("id", "district", "station", "date", "crime_type", "language",
                                     "loss", "cluster", "cluster_key", "extraction_stage")}
                  | {"accused": [a["name"] for a in f["accused"] if a["name"]],
                     "snippet": f["narrative"][:160]} for f in page],
    }


def list_clusters(conn) -> list[dict]:
    snap = snapshot(conn)
    return [{k: c[k] for k in ("key", "label", "crime_type", "size", "districts", "stations", "first", "last",
                               "strength", "loss_inr", "firs")}
            | {"suggested": [s["fir"] for s in c["suggested"]],
               "review_links": sum(e["tier"] == "review" for e in c["edges"])}
            for c in snap["clusters"]]


def get_cluster(conn, key_or_label: str) -> dict:
    snap = snapshot(conn)
    for c in snap["clusters"]:
        if key_or_label in (c["key"], c["label"]):
            idx = snap["_fir_idx"]
            sigs = [o for o in snap["offenders"] if o["cluster_key"] == c["key"]]
            nodes = [{"id": n, "district": idx[n]["district"], "station": idx[n]["station"],
                      "date": idx[n]["date"], "loss": idx[n]["loss"],
                      "accused": [a["name"] for a in idx[n]["accused"] if a["name"]]} for n in c["firs"]]
            return {**c, "nodes": nodes, "signatures": sigs}
    raise ServiceError(f"cluster {key_or_label!r} not found in run v{snap['version']}")


def explain_link(conn, fir_a: str, fir_b: str) -> dict:
    snap = snapshot(conn)
    a, b = sorted((fir_a, fir_b))
    for l in snap["links"]:
        if (l["a"], l["b"]) == (a, b):
            return {"linked": True, **l, "thresholds": {"strong": STRONG, "review": REVIEW}}
    for l in snap.get("suppressed_links", []):
        if (l["a"], l["b"]) == (a, b):
            return {"linked": False, "suppressed": True, **l}
    ca = snap["_fir_idx"].get(a, {}).get("cluster")
    cb = snap["_fir_idx"].get(b, {}).get("cluster")
    return {"linked": False, "message": f"No direct evidence links {a} and {b}.",
            "cluster_a": ca, "cluster_b": cb, "shared_cluster": bool(ca and ca == cb)}


def list_offenders(conn, limit: int = 50, kind: str | None = None) -> list[dict]:
    rows = snapshot(conn)["offenders"]
    if kind:
        rows = [o for o in rows if o["kind"].lower() == kind.lower()]
    return rows[: max(1, min(int(limit), 500))]


def list_stations(conn) -> list[dict]:
    return _summaries_applied(conn, snapshot(conn))


def station_fact_sheet(conn, district: str, station: str) -> dict:
    for s in list_stations(conn):
        if s["district"] == district and s["station"] == station:
            return s
    raise ServiceError(f"no station {station!r} in district {district!r}")


def review_queue(conn) -> dict:
    """Open items for an investigator: review-tier links and suggestions with no decision yet."""
    snap = snapshot(conn)
    dec = db.latest_decisions(conn)
    idx = snap["_fir_idx"]

    def brief(fid):
        f = idx[fid]
        return {"id": fid, "district": f["district"], "station": f["station"], "date": f["date"],
                "crime_type": f["crime_type"], "snippet": f["narrative"][:220]}

    links = [{**l, "fir_a": brief(l["a"]), "fir_b": brief(l["b"]),
              "cluster": idx[l["a"]]["cluster"]}
             for l in snap["links"]
             if l["tier"] == "review" and ("link", f"{l['a']}|{l['b']}") not in dec
             and not any(e["feature"] == "analyst_confirmed" for e in l["evidence"])]
    decided_sugg = {}
    for (etype, eid) in dec:
        if etype == "suggestion":
            anchor, _, fid = eid.partition("|")
            decided_sugg.setdefault(fid, set()).add(anchor)
    sugg = []
    for c in snap["clusters"]:
        for s in c["suggested"]:
            if decided_sugg.get(s["fir"], set()) & set(c["firs"]):
                continue
            sugg.append({**s, "cluster": c["label"], "cluster_key": c["key"], "crime_type": c["crime_type"],
                         "cluster_size": c["size"], "fir_brief": brief(s["fir"]),
                         "closest_brief": brief(s["closest"])})

    # ---- priority: what should an investigator look at first?
    gangs = {c["key"]: c for c in snap["clusters"]}
    gang_of = {f: c["key"] for c in snap["clusters"] for f in c["firs"]}
    ctx = _priority_context(snap)
    for l in links:
        g = gangs.get(gang_of.get(l["a"]))
        l.update(_priority(l.get("ml_prob"), g, [], ctx))
    for s in sugg:
        g = gangs[s["cluster_key"]]
        l_ = idx[s["fir"]]
        s.update(_priority(s.get("ml_prob"), g, [l_], ctx))
    links.sort(key=lambda x: -x["priority"])
    sugg.sort(key=lambda x: -x["priority"])
    items = sorted([{"type": "link", **l} for l in links] + [{"type": "suggestion", **s} for s in sugg],
                   key=lambda x: -x["priority"])
    return {"run_version": snap["version"], "items": items, "links": links, "suggestions": sugg,
            "decided": sum(etype != "identifier" for etype, _ in dec), "pending_rerun": _decisions_since_run(conn, snap),
            "priority_weights": PRIORITY_WEIGHTS, "model": _model_note()}


# What makes a review item urgent. Weights sum to 100; each factor is scaled to 0-1.
PRIORITY_WEIGHTS = {"likelihood": 35, "money": 20, "gang_size": 15, "spread": 15, "recency": 15}


def _priority_context(snap) -> dict:
    from datetime import date
    latest = max(date.fromisoformat(f["date"]) for f in snap["firs"])
    max_loss = max([c["loss_inr"] for c in snap["clusters"]] + [1])
    return {"latest": latest, "max_loss": max_loss}


def _priority(p_ml, gang, extra_firs, ctx) -> dict:
    """0-100 priority for one review item, with the reasons behind it.

    likelihood  the trained link model's probability that the pair is the same gang
    money       total loss of the gang (plus the suggested FIR), log-scaled
    gang_size   FIRs in the gang (10 or more = full)
    spread      districts the gang spans (3 or more = full)
    recency     how recent the gang's latest FIR is, relative to the newest FIR
    """
    import math
    from datetime import date
    loss = (gang["loss_inr"] if gang else 0) + sum(f.get("loss") or 0 for f in extra_firs)
    size = (gang["size"] if gang else 2) + len(extra_firs)
    districts = set(gang["districts"] if gang else []) | {f["district"] for f in extra_firs}
    dates = ([date.fromisoformat(gang["last"])] if gang else []) + [date.fromisoformat(f["date"]) for f in extra_firs]
    last = max(dates) if dates else ctx["latest"]
    days_old = (ctx["latest"] - last).days
    parts = {
        "likelihood": p_ml if p_ml is not None else 0.5,
        "money": min(math.log1p(loss) / math.log1p(ctx["max_loss"]), 1.0) if loss else 0.0,
        "gang_size": min(size / 10, 1.0),
        "spread": min((len(districts) - 1) / 2, 1.0) if districts else 0.0,
        "recency": 1 - min(max(days_old, 0) / 365, 1.0),
    }
    score = round(sum(PRIORITY_WEIGHTS[k] * v for k, v in parts.items()))
    text = {
        "likelihood": (">99%" if parts["likelihood"] > 0.99 else "<1%" if parts["likelihood"] < 0.01
                       else f"{round(100 * parts['likelihood'])}%") + " likely same gang"
                      + ("" if p_ml is not None else " (no model)"),
        "money": f"Rs {loss:,} involved",
        "gang_size": f"{size} FIRs",
        "spread": f"{len(districts)} district{'s' if len(districts) != 1 else ''}",
        "recency": "latest FIR " + ("is the newest" if days_old <= 0 else f"{days_old} days before the newest"),
    }
    ranked = sorted(parts, key=lambda k: -PRIORITY_WEIGHTS[k] * parts[k])
    return {"priority": score, "priority_parts": {k: round(v, 2) for k, v in parts.items()},
            "priority_why": [text[k] for k in ranked[:3]]}


def _model_note() -> dict | None:
    from src.engine import ml
    info = ml.model_info()["link_model"]
    return {"trained_on": info["trained_on"], "heldout": info["metrics"]["heldout_all_pairs"]} if info else None


def _decisions_since_run(conn, snap) -> int:
    return conn.execute("SELECT COUNT(*) FROM decisions WHERE created_at > ?", (snap["created_at"],)).fetchone()[0]


def overview(conn) -> dict:
    snap = snapshot(conn)
    return {
        "run_version": snap["version"], "run_at": snap["created_at"], "n_firs": snap["n_firs"],
        "months": snap["months"], "link_counts": snap["link_counts"], "crime_counts": snap["crime_counts"],
        "extraction_stages": snap["extraction_stages"], "status_counts": db.status_counts(conn),
        "clusters": len(snap["clusters"]), "offenders": len(snap["offenders"]),
        "clustered_firs": snap["summary"]["clustered_firs"],
        "gang_loss_inr": sum(c["loss_inr"] for c in snap["clusters"]),
        "suggestions": snap["summary"]["suggestions"],
        "top_clusters": list_clusters(conn)[:5],
        "spikes": [{"district": s["district"], "station": s["station"], **sp}
                   for s in snap["stations"] for sp in s["spikes"]],
        "districts": sorted({f["district"] for f in snap["firs"]}),
        "stations": sorted({(f["district"], f["station"]) for f in snap["firs"]}),
        "crime_types": sorted(snap["crime_counts"]),
        "eval": db.latest_eval(conn),
        "top_review": [{k: it[k] for k in ("type", "a", "b", "fir", "cluster", "cluster_key", "priority", "priority_why",
                                           "ml_prob", "score") if k in it}
                       for it in review_queue(conn)["items"][:5]],
        "models": _models_summary(),
        "eval_heldout": {"rules": db.latest_eval(conn, "heldout", "rules"),
                         "llm": db.latest_eval(conn, "heldout", "rules+llm*")},
        "pending_rerun": _decisions_since_run(conn, snap),
        "weights": snap["weights"], "thresholds": snap["thresholds"],
    }


def activity(conn, limit: int = 50) -> dict:
    return {"audit": db.recent_audit(conn, limit), "decisions": db.decision_log(conn, limit),
            "runs": db.run_history(conn)}


# ------------------------------------------------------------------ write

def submit_extraction(conn, fir_id: str, payload: dict, actor: str = "llm", force: bool = False,
                      stage: str = LLM_STAGE) -> dict:
    raw = db.get_raw_fir(conn, fir_id)
    if raw is None:
        raise ServiceError(f"FIR {fir_id!r} not found")
    if not force and db.has_accepted_extraction(conn, fir_id, stage):
        db.audit(conn, "submit_extraction_refused", fir_id, False, {"reason": "already extracted"}, actor)
        return {"accepted": False, "reasons": [f"{fir_id} already has an accepted {stage} extraction; "
                                                "pass force=true to submit a newer version"]}
    ok, reasons = validator.check(raw, payload, source="llm")
    db.save_extraction(conn, fir_id, payload, stage, actor, ok, reasons)
    db.audit(conn, "submit_extraction", fir_id, ok, {"stage": stage, "reasons": reasons or None}, actor)
    if ok:
        db.set_fir_status(conn, fir_id, "extracted", actor)
    return {"accepted": ok, "reasons": reasons,
            "next": "call run_linking() once a batch is done" if ok else "fix every reason and resubmit"}


def run_linking(conn, actor: str = "engine") -> dict:
    snap = run_engine(conn, actor=actor)
    return {
        "version": snap["version"], **snap["summary"],
        "clusters": [{"label": c["label"], "key": c["key"], "crime_type": c["crime_type"], "size": c["size"],
                      "districts": c["districts"], "suggested": [s["fir"] for s in c["suggested"]]}
                     for c in snap["clusters"]],
        "top_offenders": snap["offenders"][:10],
    }


def submit_summary(conn, district: str, station: str, text: str, actor: str = "llm") -> dict:
    snap = snapshot(conn)
    sheet = next((s for s in snap["stations"] if s["district"] == district and s["station"] == station), None)
    if sheet is None:
        raise ServiceError(f"no station {station!r} in district {district!r}")
    ok, bad = check_summary(text, sheet)
    target = f"{district}/{station}"
    if not ok:
        db.audit(conn, "submit_summary_rejected", target, False, {"unmatched": bad}, actor)
        return {"accepted": False, "unmatched_numbers": bad,
                "reason": "every number must come from station_fact_sheet(); remove or correct these"}
    db.save_summary(conn, district, station, snap["version"], text.strip(), actor)
    db.audit(conn, "submit_summary", target, True, {"run_version": snap["version"]}, actor)
    return {"accepted": True, "run_version": snap["version"]}


def excluded_identifiers(conn) -> list[dict]:
    return snapshot(conn).get("excluded_identifiers", [])


def decide(conn, entity_type: str, a: str, b: str, decision: str, reason: str = "",
           analyst: str = "analyst", rerun: bool = False) -> dict:
    """Record an investigator decision.

    entity_type 'link':        a, b = the two FIRs of a link
    entity_type 'suggestion':  a = cluster key (or label), b = the suggested FIR
    entity_type 'identifier':  a = 'phone' or 'upi', b = the value. 'rejected' marks it as
                               not the accused's (never links FIRs); 'confirmed' restores it
    """
    if decision not in ("confirmed", "rejected"):
        raise ServiceError("decision must be 'confirmed' or 'rejected'")
    if not analyst or not analyst.strip():
        raise ServiceError("analyst name is required")
    snap = snapshot(conn)
    idx = snap["_fir_idx"]
    if entity_type == "link":
        if a not in idx or b not in idx or a == b:
            raise ServiceError("both FIRs must exist and differ")
        x, y = sorted((a, b))
        eid = f"{x}|{y}"
    elif entity_type == "suggestion":
        cl = next((c for c in snap["clusters"] if a in (c["key"], c["label"])), None)
        if cl is None:
            raise ServiceError(f"cluster {a!r} not found")
        if b not in idx:
            raise ServiceError(f"FIR {b!r} not found")
        if decision == "confirmed":
            # anchor the confirmed link on the most similar member, not just the key
            s = next((s for s in cl["suggested"] if s["fir"] == b), None)
            anchor = s["closest"] if s else cl["key"]
        else:
            anchor = cl["key"]
        eid = f"{anchor}|{b}"
    elif entity_type == "identifier":
        if a not in ("phone", "upi"):
            raise ServiceError("identifier kind must be 'phone' or 'upi'")
        value = b.strip().lower() if a == "upi" else (canon_phone(b) or b.strip())
        if not any(value in f["identifiers"][a + "s"] for f in idx.values()):
            raise ServiceError(f"{a} {b!r} not found in any FIR")
        eid = f"{a}|{value}"
    else:
        raise ServiceError("entity_type must be 'link', 'suggestion' or 'identifier'")

    did = db.add_decision(conn, entity_type, eid, decision, reason, analyst.strip())
    db.audit(conn, "decision", eid, True, {"type": entity_type, "decision": decision, "reason": reason}, analyst)
    out = {"recorded": True, "decision_id": did, "entity_type": entity_type, "entity_id": eid,
           "decision": decision, "takes_effect": "on the next engine run"}
    if rerun:
        out["run"] = run_linking(conn, actor=analyst)
        out["takes_effect"] = f"applied in run v{out['run']['version']}"
    return out


# ------------------------------------------------------------------ tool operations

def system_status(conn) -> dict:
    """Everything the status panel shows: model server, FIR backlog, last engine run."""
    from src import settings
    from src.llm import ollama
    st = ollama.status()
    awaiting = [r["fir_id"] for r in db.firs_by_status(conn, "awaiting_extraction")]
    failed = db.rejected_attempts(conn, LLM_STAGE)
    exhausted = sum(1 for f in awaiting if failed.get(f, 0) >= 2)
    run = conn.execute("SELECT version, created_at FROM runs ORDER BY version DESC LIMIT 1").fetchone()
    counts = db.status_counts(conn)
    return {
        "ollama": st,
        "num_ctx": ollama.num_ctx(),
        "firs": {"total": db.count_firs(conn), "extracted": counts.get("extracted", 0),
                 "awaiting": len(awaiting), "ready_for_llm": len(awaiting) - exhausted,
                 "failed_llm": exhausted},
        "last_run": {"version": run["version"], "created_at": run["created_at"]} if run else None,
        "pending_rerun": conn.execute(
            "SELECT COUNT(*) FROM decisions WHERE created_at > ?", (run["created_at"],)).fetchone()[0] if run else 0,
        "db": str(settings.db_path()),
    }


def form_reference() -> dict:
    """Districts/stations and choices for the Add FIR form."""
    from src.ingest.loader import ACCUSED_STATUS, LANGUAGES, load_gazetteer
    from src.settings import data_dir
    gaz = load_gazetteer(data_dir()) or {}
    sections = json.loads((data_dir() / "sections.json").read_text(encoding="utf-8"))["sections"]
    return {
        "districts": {d: sorted(s) for d, s in sorted(gaz.items())},
        "languages": sorted(LANGUAGES),
        "accused_status": sorted(ACCUSED_STATUS),
        "sections": [{"section": s["section"], "description": s["description"]} for s in sections],
    }


def next_fir_id(conn, district: str, station: str, date: str) -> str:
    """Suggest the next FIR id in the dataset's style, e.g. AGR-SIK-0014-2025."""
    import re
    year = (date or "")[:4] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date or "") else "0000"
    prefix = None
    for r in conn.execute("SELECT fir_id FROM firs WHERE district=? AND police_station=? LIMIT 1", (district, station)):
        m = re.match(r"^([A-Z]+-[A-Z]+)-", r[0])
        prefix = m.group(1) if m else None
    if not prefix:
        clean = lambda s: re.sub(r"[^A-Za-z]", "", s).upper()[:3] or "X"  # noqa: E731
        prefix = f"{clean(district)}-{clean(station)}"
    serials = [int(m.group(1)) for (fid,) in conn.execute("SELECT fir_id FROM firs WHERE fir_id LIKE ?", (f"{prefix}-%-{year}",))
               if (m := re.match(rf"^{re.escape(prefix)}-(\d+)-{year}$", fid))]
    return f"{prefix}-{(max(serials) + 1) if serials else 1:04d}-{year}"


def import_firs(conn, records: list, relink: bool = True, actor: str = "analyst") -> dict:
    """Add new FIRs: validate, store, rule-extract, and (optionally) re-link so they show up."""
    from src.engine.seed_baseline import seed_baseline
    from src.ingest.loader import ingest_records
    from src.settings import data_dir
    if not isinstance(records, list) or not records:
        raise ServiceError("send a non-empty list of FIR records")
    if len(records) > 5000:
        raise ServiceError("at most 5000 FIRs per upload")
    results = ingest_records(conn, records, data_dir())
    ok = [r["fir_id"] for r in results if r["ok"]]
    db.audit(conn, "import_firs", f"{len(ok)} new", True,
             {"accepted": ok[:50], "rejected": [r for r in results if not r["ok"]][:50]}, actor)
    out = {"accepted": len(ok), "rejected": len(results) - len(ok), "results": results, "run_version": None}
    if ok:
        seed_baseline(conn)
        if relink:
            out["run_version"] = run_linking(conn, actor=actor)["version"]
    return out


def _models_summary() -> dict:
    from src.engine import ml
    from src.engine.baseline import classifier_mode
    info = ml.model_info()
    lm = info["link_model"]
    spec = ml.load_link_model().spec if lm else {}
    return {
        "crime_classifier": {"active": info["crime_classifier"] and classifier_mode() == "ml",
                             "metrics": spec.get("crime_classifier_metrics")},
        "link_model": {"active": bool(lm), "metrics": lm["metrics"] if lm else None,
                       "weights": lm["weights"] if lm else []},
    }
