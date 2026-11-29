"""API smoke tests."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(fresh_db):
    from src.api.main import app
    return TestClient(app)


def test_api_reads(client):
    for url in ["/api/health", "/api/overview", "/api/clusters", "/api/offenders", "/api/stations",
                "/api/review", "/api/activity", "/api/firs?q=ybl", "/"]:
        assert client.get(url).status_code == 200, url
    key = client.get("/api/clusters").json()[0]["key"]
    c = client.get(f"/api/clusters/{key}").json()
    assert c["nodes"] and c["edges"]
    fid = c["firs"][0]
    assert client.get(f"/api/firs/{fid}").json()["cluster_key"] == key
    assert client.get("/api/firs/NOPE").status_code == 404


def test_api_overview_has_no_answer_key_details(client):
    ev = client.get("/api/overview").json()["eval"]
    assert ev["gangs_recovered"] == 10
    assert "per_gang" not in ev and "misclassified" not in ev


def test_api_decision_requires_analyst(client):
    s = client.get("/api/review").json()["suggestions"][0]
    r = client.post("/api/decisions", json={"entity_type": "suggestion", "a": s["cluster_key"], "b": s["fir"],
                                            "decision": "confirmed", "analyst": ""})
    assert r.status_code == 422
    r = client.post("/api/decisions", json={"entity_type": "suggestion", "a": s["cluster_key"], "b": s["fir"],
                                            "decision": "confirmed", "analyst": "SI Test"})
    assert r.status_code == 200 and r.json()["run"]["version"] == 2

