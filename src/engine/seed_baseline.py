"""engine/seed_baseline.py — rule extraction for FIRs that have no extraction yet.

The baseline is a safety net so the engine always has something to link on.
It does NOT change FIR status: FIRs stay 'awaiting_extraction' until the
LLM reads them, so get_pending_firs always returns the FIRs it has not done.
Grounding checks still apply to rule output.
"""
from src.engine.baseline import classify_many
from src.engine.config import ENGINE_VERSION
from src.engine.validator import check
from src.ingest.normalize import normalize_fir
from src.ingest.rule_extract import rule_extract
from src.store import db

STAGE = "rule_baseline"


def baseline_payload(f: dict, classified: tuple | None = None) -> dict:
    x = rule_extract(f)
    ct, conf, source = classified or classify_many([f])[0]
    return {
        "crime_type": ct,
        "crime_type_conf": conf,
        "crime_type_source": source,
        "mo_slots": {},
        "identifiers": {k: x[k] for k in ("phones", "upis", "vehicle_regs", "vehicle_last4", "vehicle_desc")},
        "people": [],
    }


def seed_baseline(conn) -> tuple[int, int]:
    have = set(db.best_extractions(conn))
    ver = db.next_extraction_version(conn)
    todo = [raw for raw in db.all_raw_firs(conn) if raw["fir_id"] not in have]
    firs = [normalize_fir(raw) for raw in todo]
    passed = failed = 0
    for raw, f, classified in zip(todo, firs, classify_many(firs)):   # one batched classifier call
        payload = baseline_payload(f, classified)
        ok, reasons = check(raw, payload, source=STAGE)
        db.save_extraction(conn, raw["fir_id"], payload, STAGE, ENGINE_VERSION, ok, reasons, version=ver)
        if ok:
            passed += 1
        else:
            failed += 1
            db.audit(conn, "validation_fail", raw["fir_id"], False, {"stage": STAGE, "reasons": reasons}, ENGINE_VERSION)
    return passed, failed
