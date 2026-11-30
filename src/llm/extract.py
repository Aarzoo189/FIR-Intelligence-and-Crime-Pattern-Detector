"""llm/extract.py — FIR extraction with a local Ollama model.

The prompt lives in src/prompts/extraction.md.

For each FIR awaiting extraction:
  1. ask the model for a JSON extraction (schema-constrained output)
  2. normalise formats only (phone digits, UPI case, plate spacing); never invent or drop facts
  3. submit through service.submit_extraction -> engine.validator
  4. if rejected, send the validator's reasons back and let the model fix it (once by default)

A FIR that stays rejected keeps its rule-baseline extraction and is skipped on
later runs (use retry_failed=True to try again). Every attempt is stored and audited.
"""
import json
import re
import time

from src import service
from src.engine import validator
from src.ingest.normalize import canon_phone
from src.llm import ollama
from src.store import db

STAGE = service.LLM_STAGE



def _schema(crime_types: list[str]) -> dict:
    arr = lambda: {"type": "array", "items": {"type": "string"}}  # noqa: E731
    return {
        "type": "object",
        "properties": {
            "crime_type": {"type": "string", "enum": crime_types},
            "crime_type_conf": {"type": "number"},
            "mo_slots": {"type": "array", "items": {
                "type": "object",
                "properties": {"slot": {"type": "string"}, "value": {"type": "string"}, "quote": {"type": "string"}},
                "required": ["slot", "value", "quote"]}},
            "phones": arr(), "upis": arr(), "vehicle_regs": arr(), "vehicle_last4": arr(),
            "vehicle_desc": {"type": "string"},
            "people": {"type": "array", "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "alias": {"type": "string"},
                               "father_name": {"type": "string"},
                               "role": {"type": "string", "enum": ["accused", "victim", "witness"]},
                               "quote": {"type": "string"}},
                "required": ["name", "role", "quote"]}},
        },
        "required": ["crime_type", "crime_type_conf", "mo_slots", "phones", "upis", "vehicle_regs",
                     "vehicle_last4", "vehicle_desc", "people"],
    }


def system_prompt() -> str:
    ref = validator.reference()
    ct_lines = "\n".join(f"- {c['id']}: {c['description']}" for c in ref["taxonomy"]["crime_types"])
    slot_lines = "\n".join(f"- {ct}: " + "; ".join(f"{s['slot']} ({s['description']})" for s in slots)
                           for ct, slots in ref["mo_schema"]["slots_by_crime_type"].items())
    return (ollama.load_prompt("extraction.md")
            .replace("{crime_types}", ct_lines).replace("{slots}", slot_lines))


def fir_message(f: dict) -> str:
    return json.dumps({
        "fir_id": f["fir_id"], "sections": f["sections"], "property": f["property"],
        "accused_field": f["accused_field"], "language": f["language"], "narrative": f["narrative"],
    }, ensure_ascii=False)


def to_payload(out: dict) -> dict:
    """Model output -> validator payload. Format normalisation only."""
    def phones(xs):
        res = []
        for x in xs or []:
            p = canon_phone(str(x))
            res.append(p if p else str(x))  # keep the bad value so the validator reports it
        return sorted(set(res))

    def blank(v):
        return None if v in (None, "", "null", "None") else v

    slots = {}
    for s in out.get("mo_slots") or []:
        if isinstance(s, dict) and s.get("slot"):
            slots[s["slot"]] = {"value": s.get("value"), "quote": s.get("quote")}
    people = []
    for p in out.get("people") or []:
        if isinstance(p, dict):
            people.append({"name": p.get("name"), "alias": blank(p.get("alias")),
                           "father_name": blank(p.get("father_name")), "role": p.get("role"),
                           "quote": p.get("quote")})
    return {
        "crime_type": out.get("crime_type"),
        "crime_type_conf": out.get("crime_type_conf"),
        "mo_slots": slots,
        "identifiers": {
            "phones": phones(out.get("phones")),
            "upis": sorted({str(u).strip().lower() for u in out.get("upis") or []}),
            "vehicle_regs": sorted({re.sub(r"[\s-]", "", str(v)).upper() for v in out.get("vehicle_regs") or []}),
            "vehicle_last4": sorted({str(v).strip() for v in out.get("vehicle_last4") or []}),
            "vehicle_desc": blank((out.get("vehicle_desc") or "").strip().lower()),
        },
        "people": people,
    }


def extract_one(conn, fir: dict, model: str, max_attempts: int = 2, actor: str | None = None) -> dict:
    """Extract one pending FIR. Returns {fir_id, accepted, attempts, reasons, seconds}."""
    actor = actor or f"ollama:{model}"
    schema = _schema(sorted(validator.reference()["crime_types"]))
    messages = [{"role": "system", "content": system_prompt()},
                {"role": "user", "content": fir_message(fir)}]
    t0 = time.time()
    result = {"fir_id": fir["fir_id"], "accepted": False, "attempts": 0, "reasons": []}
    for attempt in range(1, max_attempts + 1):
        result["attempts"] = attempt
        try:
            out, raw = ollama.chat_json(model, messages, schema)
        except ollama.OllamaError as e:
            if "cannot reach" in str(e):
                raise
            result["reasons"] = [str(e)]
            db.audit(conn, "llm_error", fir["fir_id"], False, {"error": str(e)}, actor)
            break
        r = service.submit_extraction(conn, fir["fir_id"], to_payload(out), actor=actor, stage=STAGE)
        result["accepted"], result["reasons"] = r["accepted"], r["reasons"]
        if r["accepted"]:
            break
        messages += [{"role": "assistant", "content": raw},
                     {"role": "user", "content": "The validator rejected your extraction:\n- "
                      + "\n- ".join(r["reasons"])
                      + "\nFix every problem and return the complete corrected JSON. "
                        "Quotes must be copied character-for-character from the narrative; "
                        "remove anything you cannot support with an exact quote."}]
    result["seconds"] = round(time.time() - t0, 1)
    return result


def pending_batch(conn, n: int, max_attempts: int = 2, retry_failed: bool = False) -> tuple[list[str], int]:
    """FIR ids to extract next, and how many pending FIRs are skipped after earlier failures."""
    failed_before = {} if retry_failed else db.rejected_attempts(conn, STAGE)
    batch, skipped = [], 0
    for raw in db.firs_by_status(conn, "awaiting_extraction"):
        if failed_before.get(raw["fir_id"], 0) >= max_attempts:
            skipped += 1
            continue
        if len(batch) < n:
            batch.append(raw["fir_id"])
    return batch, skipped


def extract_pending(conn, n: int = 10, model: str | None = None, max_attempts: int = 2,
                    retry_failed: bool = False, on_result=None, on_batch=None, should_stop=None) -> dict:
    """on_batch(total) is called once with the batch size; should_stop() is checked between FIRs."""
    model = model or ollama.default_model()
    batch, skipped = pending_batch(conn, n, max_attempts, retry_failed)
    if on_batch:
        on_batch(len(batch))
    results = []
    for fid in batch:
        if should_stop and should_stop():
            break
        res = extract_one(conn, _pending_view(conn, fid), model, max_attempts)
        results.append(res)
        if on_result:
            on_result(res)
    acc = sum(r["accepted"] for r in results)
    return {"model": model, "processed": len(results), "accepted": acc, "rejected": len(results) - acc,
            "skipped_after_failures": skipped,
            "results": results}


def _pending_view(conn, fir_id: str) -> dict:
    from src.ingest.normalize import normalize_fir
    raw = db.get_raw_fir(conn, fir_id)
    f = normalize_fir(raw)
    return {"fir_id": f["id"], "sections": f["sections"], "property": f["property"], "language": f["language"],
            "accused_field": [{"name": a["name"], "alias": a["alias"], "father_name": a["father"],
                               "status": a["status"]} for a in f["accused"]],
            "narrative": f["narrative"]}
