"""Ollama runner with a fake model: no server needed."""
import json

import pytest

from src import service
from src.llm import extract, ollama, summarize
from src.store import db


class FakeModel:
    """Returns queued answers in order and records the conversations it saw."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, model, messages, schema, **kw):
        self.calls.append([dict(m) for m in messages])
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a, json.dumps(a)


def good_answer(fir):
    """A correct answer built from the rule extraction, in the model's output shape."""
    from src.engine.seed_baseline import baseline_payload
    from src.ingest.normalize import normalize_fir
    p = baseline_payload(normalize_fir(fir))
    i = p["identifiers"]
    first = fir["narrative"].split(".")[0]
    return {"crime_type": p["crime_type"], "crime_type_conf": 0.9,
            "mo_slots": [], "phones": [f"+91 {x}" for x in i["phones"]], "upis": [u.upper() for u in i["upis"]],
            "vehicle_regs": i["vehicle_regs"], "vehicle_last4": i["vehicle_last4"],
            "vehicle_desc": i["vehicle_desc"] or "", "people": [], "_first": first}


def test_format_normalisation_only():
    p = extract.to_payload({"crime_type": "job_scam", "crime_type_conf": 0.9,
                            "mo_slots": [{"slot": "job_type", "value": "x", "quote": "q"}],
                            "phones": ["+91 90000 73564", "112"], "upis": ["Support.69@YBL"],
                            "vehicle_regs": ["up 80 cd-2690"], "vehicle_last4": [" 1234"], "vehicle_desc": "",
                            "people": [{"name": "A", "role": "accused", "quote": "A", "alias": "", "father_name": "null"}]})
    assert p["identifiers"]["phones"] == ["112", "9000073564"]      # bad value kept for the validator
    assert p["identifiers"]["upis"] == ["support.69@ybl"]
    assert p["identifiers"]["vehicle_regs"] == ["UP80CD2690"]
    assert p["identifiers"]["vehicle_desc"] is None
    assert p["mo_slots"] == {"job_type": {"value": "x", "quote": "q"}}
    assert p["people"][0]["alias"] is None and p["people"][0]["father_name"] is None


def test_accepted_first_try(fresh_db, monkeypatch):
    conn, _ = fresh_db
    raw = db.firs_by_status(conn, "awaiting_extraction", 1)[0]
    fake = FakeModel([good_answer(raw)])
    monkeypatch.setattr(ollama, "chat_json", fake)
    rep = extract.extract_pending(conn, n=1, model="fake")
    assert rep["accepted"] == 1 and rep["results"][0]["attempts"] == 1
    assert db.get_raw_fir(conn, raw["fir_id"])["_status"] == "extracted"
    hist = db.extraction_history(conn, raw["fir_id"])
    assert hist[-1]["stage"] == extract.STAGE and hist[-1]["produced_by"] == "ollama:fake"


def test_rejection_is_fed_back_and_fixed(fresh_db, monkeypatch):
    conn, _ = fresh_db
    raw = db.firs_by_status(conn, "awaiting_extraction", 1)[0]
    bad = {**good_answer(raw), "phones": ["9111111111"],
           "people": [{"name": "Unknown", "role": "accused", "quote": "x"}]}
    fake = FakeModel([bad, good_answer(raw)])
    monkeypatch.setattr(ollama, "chat_json", fake)
    r = extract.extract_one(conn, extract._pending_view(conn, raw["fir_id"]), "fake")
    assert r["accepted"] and r["attempts"] == 2
    feedback = fake.calls[1][-1]["content"]
    assert "does not appear" in feedback and "Rule 2" in feedback
    assert [h["accepted"] for h in db.extraction_history(conn, raw["fir_id"])][-2:] == [False, True]


def test_failed_fir_is_skipped_next_time(fresh_db, monkeypatch):
    conn, _ = fresh_db
    raw = db.firs_by_status(conn, "awaiting_extraction", 1)[0]
    bad = {**good_answer(raw), "crime_type": "arson"}
    monkeypatch.setattr(ollama, "chat_json", FakeModel([bad, bad]))
    rep = extract.extract_pending(conn, n=1, model="fake")
    assert rep["accepted"] == 0
    assert db.get_raw_fir(conn, raw["fir_id"])["_status"] == "awaiting_extraction"   # still on baseline
    nxt = FakeModel([good_answer(db.firs_by_status(conn, "awaiting_extraction", 2)[1])])
    monkeypatch.setattr(ollama, "chat_json", nxt)
    rep = extract.extract_pending(conn, n=1, model="fake")
    assert rep["results"][0]["fir_id"] != raw["fir_id"] and rep["skipped_after_failures"] == 1


def test_unreachable_server_stops_the_run(fresh_db, monkeypatch):
    conn, _ = fresh_db
    monkeypatch.setattr(ollama, "chat_json", FakeModel([ollama.OllamaError("cannot reach Ollama at x")]))
    with pytest.raises(ollama.OllamaError):
        extract.extract_pending(conn, n=1, model="fake")


def test_llm_missing_identifier_does_not_lose_link(fresh_db, monkeypatch):
    """If the model skips a phone the rules found, the link survives (identifier union)."""
    conn, out = fresh_db
    strong = next(l for l in out["snapshot"]["links"] if l["evidence"][0]["feature"] == "phone")
    raw = db.get_raw_fir(conn, strong["a"])
    ans = {**good_answer(raw), "phones": [], "upis": []}
    monkeypatch.setattr(ollama, "chat_json", FakeModel([ans]))
    assert extract.extract_one(conn, extract._pending_view(conn, raw["fir_id"]), "fake")["accepted"]
    service.run_linking(conn)
    assert service.explain_link(conn, strong["a"], strong["b"])["linked"]


def test_summary_retry_with_unmatched_numbers(fresh_db, monkeypatch):
    conn, _ = fresh_db
    s = service.list_stations(conn)[0]
    fake = FakeModel([{"summary": f"{s['station']} logged about {s['total'] + 7} FIRs."},
                      {"summary": f"{s['station']} logged {s['total']} FIRs."}])
    monkeypatch.setattr(ollama, "chat_json", fake)
    r = summarize.summarize_station(conn, s["district"], s["station"], "fake")
    assert r["accepted"] and r["attempts"] == 2
    assert str(s["total"] + 7) in fake.calls[1][-1]["content"]
    assert service.station_fact_sheet(conn, s["district"], s["station"])["summary_source"] == "ollama:fake"
