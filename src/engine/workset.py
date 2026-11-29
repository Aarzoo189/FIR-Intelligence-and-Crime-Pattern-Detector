"""engine/workset.py — rebuild the in-memory FIR list the engine works on.

For every FIR in the store: normalise the raw record, then overlay its most
trusted accepted extraction (the LLM over the rule baseline):

  crime_type   from the extraction
  x            identifiers from the extraction
  accused      the FIR's structured accused field, plus every named accused
               the LLM found in the narrative (deduplicated by name)
  mo_slots     the LLM's MO slots, for display
  evidence     character spans for highlighting: rule spans + LLM quotes
"""
from src.engine.baseline import classify, classify_many
from src.engine.link import person_key
from src.engine.validator import norm
from src.ingest.normalize import normalize_fir, normalize_person
from src.ingest.rule_extract import rule_extract
from src.store import db


def _find_span(narrative: str, quote: str):
    """Locate *quote* in *narrative* (case/whitespace-insensitive) -> (start, end) or None."""
    import re
    parts = [re.escape(p) for p in quote.split()]
    if not parts:
        return None
    m = re.search(r"\s+".join(parts), narrative, re.IGNORECASE)
    return (m.start(), m.end()) if m else None


def build_workset(conn) -> list[dict]:
    exts = db.best_extractions(conn)
    firs = []
    for raw in db.all_raw_firs(conn):
        f = normalize_fir(raw)
        f["status"] = raw.get("_status")
        rx = rule_extract(f)
        ext = exts.get(f["id"])
        if ext is None:  # not seeded yet: fall back to rules, flagged
            ct, conf, _ = classify(f)
            payload = {"crime_type": ct, "crime_type_conf": conf, "mo_slots": {}, "people": [],
                       "identifiers": {k: rx[k] for k in ("phones", "upis", "vehicle_regs", "vehicle_last4", "vehicle_desc")}}
            ext = {"stage": "unseeded_rules", "version": 0, "payload": payload}
        p = ext["payload"]
        ids = p.get("identifiers") or {}
        f["crime_type"] = p.get("crime_type") or "other"
        f["ct_conf"] = p.get("crime_type_conf")
        f["ct_source"] = p.get("crime_type_source") or ("llm" if ext["stage"] not in ("rule_baseline", "unseeded_rules") else "rules")
        f["extraction_stage"] = ext["stage"]
        f["extraction_version"] = ext["version"]
        f["mo_slots"] = p.get("mo_slots") or {}
        # Identifiers: union of the LLM's (validated, grounded) and the rules' (regex
        # spans in the narrative). Small models sometimes skip an identifier the
        # regex catches; a missed phone means a missed link, while the union can
        # never add an identifier that is not in the narrative.
        def merged(k):
            return sorted(set(ids.get(k) or []) | set(rx[k]))

        f["x"] = {
            "phones": merged("phones"),
            "upis": merged("upis"),
            "vehicle_regs": merged("vehicle_regs"),
            "vehicle_last4": merged("vehicle_last4"),
            "vehicle_desc": ids.get("vehicle_desc") or rx["vehicle_desc"],
            "amounts": rx["amounts"],
        }

        known = {person_key(a["name"]) for a in f["accused"] if a["name"]}
        for person in p.get("people") or []:
            if person.get("role") != "accused":
                continue
            np = normalize_person({**person, "status": "named_in_narrative", "source": ext["stage"]})
            if np["name"] and person_key(np["name"]) not in known:
                known.add(person_key(np["name"]))
                f["accused"].append(np)

        spans = list(rx["evidence"])
        quotes = [(f"mo:{k}", v.get("quote")) for k, v in f["mo_slots"].items() if isinstance(v, dict)]
        quotes += [(f"person:{q.get('name')}", q.get("quote")) for q in p.get("people") or []]
        for kind, q in quotes:
            if q and (sp := _find_span(f["narrative"], q)):
                spans.append({"kind": kind, "value": q, "start": sp[0], "end": sp[1]})
        f["evidence"] = spans
        firs.append(f)

    # FIRs still on the baseline get their crime type from the current baseline
    # classifier (trained model if available), so a newly trained model applies to
    # existing databases without rewriting stored extractions (Rule 5).
    base = [f for f in firs if f["extraction_stage"] in ("rule_baseline", "unseeded_rules")]
    for f, (ct, conf, source) in zip(base, classify_many(base)):
        f["crime_type"], f["ct_conf"], f["ct_source"] = ct, conf, source
    return firs
