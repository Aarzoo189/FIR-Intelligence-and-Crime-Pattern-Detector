"""Tool features: adding FIRs, ID suggestion, system status, background model jobs."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from src import service
from src.llm import ollama
from src.store import db


def new_fir(fir_id="LKO-HAZ-0901-2025", **over):
    r = {
        "fir_id": fir_id, "district": "Lucknow", "police_station": "Hazratganj",
        "date_reported": "2025-06-11", "date_occurred": "2025-06-10", "time_occurred": "14:30",
        "sections": ["BNS 318(4)"],
        "complainant": {"name": "Test Person", "age": 40, "gender": "M", "phone": "7000011111"},
        "accused": [], "property": {"type": "cash (online transfer)", "value_inr": 5000}, "language": "en",
        "narrative": "The complainant received a call from mobile number 9000012345 and paid a security "
                     "deposit for a part time job to UPI ID test.1@ybl.",
    }
    r.update(over)
    return r


@pytest.fixture()
def client(fresh_db):
    from src.api.main import app
    return TestClient(app)


def wait_job(client, jid, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/jobs/{jid}").json()
        if j["status"] not in ("starting", "running"):
            return j
        time.sleep(0.1)
    raise AssertionError("job did not finish")


# ---------------------------------------------------------------- adding FIRs

def test_import_validates_and_links(client):
    bad = new_fir("X-1", district="Nowhere", narrative="too short", date_occurred="2099-01-01")
    r = client.post("/api/firs/import", json={"firs": [new_fir(), bad, new_fir()]}).json()
    assert (r["accepted"], r["rejected"]) == (1, 2)
    reasons = " ".join(r["results"][1]["reasons"])
    assert "unknown district" in reasons and "too short" in reasons
    assert r["results"][2]["reasons"] == ["duplicate fir_id in this upload"]
    assert r["run_version"] == 2
    f = client.get("/api/firs/LKO-HAZ-0901-2025").json()
    assert f["identifiers"]["phones"] == ["9000012345"] and f["status"] == "awaiting_extraction"
    # existing FIRs are never overwritten
    again = client.post("/api/firs/import", json={"firs": [new_fir()]}).json()
    assert again["results"][0]["reasons"] == ["a FIR with this fir_id already exists"]


def test_import_unknown_accused_is_not_a_person(client):
    rec = new_fir(accused=[{"name": "Unknown", "status": "unknown"}])
    assert client.post("/api/firs/import", json={"firs": [rec]}).json()["accepted"] == 1
    f = client.get(f"/api/firs/{rec['fir_id']}").json()
    assert all(a["name"] is None for a in f["accused"])


def test_import_field_checks():
    from src.ingest.loader import record_problems
    gaz = {"Lucknow": {"Hazratganj"}}
    assert record_problems(new_fir(), gaz) == []
    p = record_problems(new_fir(date_reported="2025-06-01", time_occurred="25:99",
                                complainant={"name": "", "age": 300}, property={"type": "x", "value_inr": -5}), gaz)
    joined = " ".join(p)
    assert "HH:MM" in joined and "complainant.name" in joined and "value_inr" in joined


def test_next_fir_id_follows_dataset_style(fresh_db):
    conn, _ = fresh_db
    fid = service.next_fir_id(conn, "Agra", "Sikandra", "2025-03-01")
    assert fid.startswith("AGR-SIK-") and fid.endswith("-2025")
    assert db.get_raw_fir(conn, fid) is None
    assert service.next_fir_id(conn, "Agra", "Sikandra", "")[-4:] == "0000"


def test_form_reference(client):
    ref = client.get("/api/form-reference").json()
    assert "Hazratganj" in ref["districts"]["Lucknow"] and ref["sections"]


# ---------------------------------------------------------------- system + jobs

def test_system_status(client, monkeypatch):
    monkeypatch.setattr(ollama, "status", lambda: {"reachable": False, "host": "h", "error": "down", "model": "m"})
    s = client.get("/api/system").json()
    assert s["firs"]["total"] == 200 and s["firs"]["ready_for_llm"] == 200
    assert s["last_run"]["version"] == 1 and s["ollama"]["reachable"] is False


def test_job_refused_when_ollama_down(client, monkeypatch):
    monkeypatch.setattr(ollama, "status", lambda: {"reachable": False, "host": "h", "error": "down", "model": "m"})
    r = client.post("/api/jobs/extract", json={"n": 2})
    assert r.status_code == 503 and "not running" in r.json()["detail"]


def _fake_ollama(monkeypatch, answer_for):
    monkeypatch.setattr(ollama, "status", lambda: {"reachable": True, "host": "h", "models": ["fake"], "model": "fake",
                                                   "model_available": True})

    def chat(model, messages, schema, **kw):
        fir = json.loads(messages[1]["content"])
        out = answer_for(fir)
        return out, json.dumps(out)
    monkeypatch.setattr(ollama, "chat_json", chat)


def _answer_from_rules(fir_view):
    from src.engine.seed_baseline import baseline_payload
    from src.ingest.normalize import normalize_fir
    from src.store import db as _db
    from src import settings
    conn = _db.init_db(settings.db_path())
    p = baseline_payload(normalize_fir(_db.get_raw_fir(conn, fir_view["fir_id"])))
    conn.close()
    i = p["identifiers"]
    return {"crime_type": p["crime_type"], "crime_type_conf": 0.9, "mo_slots": [], "phones": i["phones"],
            "upis": i["upis"], "vehicle_regs": i["vehicle_regs"], "vehicle_last4": i["vehicle_last4"],
            "vehicle_desc": i["vehicle_desc"] or "", "people": []}


def test_extraction_job_runs_and_relinks(client, monkeypatch):
    _fake_ollama(monkeypatch, _answer_from_rules)
    j = client.post("/api/jobs/extract", json={"n": 3}).json()
    assert j["status"] in ("starting", "running") and j["params"]["model"] == "fake"
    assert client.post("/api/jobs/summarize", json={}).status_code == 409   # one job at a time
    done = wait_job(client, j["id"])
    assert done["status"] == "done", done["error"]
    assert (done["total"], done["processed"], done["accepted"]) == (3, 3, 3)
    assert done["result"]["relinked"]["version"] == 2
    assert client.get("/api/system").json()["firs"]["extracted"] == 3


def test_job_failures_are_reported(client, monkeypatch):
    _fake_ollama(monkeypatch, lambda fir: {"crime_type": "arson"})
    done = wait_job(client, client.post("/api/jobs/extract", json={"n": 2}).json()["id"])
    assert done["status"] == "done" and done["rejected"] == 2 and done["result"]["relinked"] is None
    assert "unknown crime_type" in done["log"][0]["note"]


def test_job_cancel(client, monkeypatch):
    def slow(fir):
        time.sleep(0.3)
        return _answer_from_rules(fir)
    _fake_ollama(monkeypatch, slow)
    j = client.post("/api/jobs/extract", json={"n": 20}).json()
    time.sleep(0.4)
    assert client.post(f"/api/jobs/{j['id']}/cancel").status_code == 200
    done = wait_job(client, j["id"])
    assert done["status"] == "cancelled" and done["processed"] < 20


def test_summary_job(client, monkeypatch):
    def answer(sheet):
        return {"summary": f"{sheet['station']} registered {sheet['total']} FIRs."}
    _fake_ollama(monkeypatch, answer)
    done = wait_job(client, client.post("/api/jobs/summarize", json={"district": "Agra"}).json()["id"])
    assert done["status"] == "done" and done["total"] == 4 and done["accepted"] == 4
