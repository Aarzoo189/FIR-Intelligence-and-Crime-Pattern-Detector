"""api/main.py — FastAPI backend for the investigator dashboard.

    uvicorn src.api.main:app --reload        -> http://localhost:8000
"""
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src import service, settings
from src.store import db

app = FastAPI(title="FIR Intelligence & Crime Pattern Detector", version="2.0")
DASH = Path(__file__).resolve().parents[1] / "dashboard"


def get_conn():
    conn = db.init_db(settings.db_path())
    try:
        yield conn
    finally:
        conn.close()


def call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.ServiceError as e:
        msg = str(e)
        raise HTTPException(status_code=404 if "not found" in msg or "No engine run" in msg else 400, detail=msg)


@app.get("/api/overview")
def overview(conn=Depends(get_conn)):
    return call(service.overview, conn)


@app.get("/api/clusters")
def clusters(conn=Depends(get_conn)):
    return call(service.list_clusters, conn)


@app.get("/api/clusters/{key}")
def cluster(key: str, conn=Depends(get_conn)):
    return call(service.get_cluster, conn, key)


@app.get("/api/firs")
def firs(district: str | None = None, station: str | None = None, crime_type: str | None = None,
         date_from: str | None = None, date_to: str | None = None, q: str | None = None,
         cluster: str | None = None, limit: int = 50, offset: int = 0, conn=Depends(get_conn)):
    return call(service.search_firs, conn, district, station, crime_type, date_from, date_to, q, cluster, limit, offset)


@app.get("/api/firs/{fir_id}")
def fir(fir_id: str, conn=Depends(get_conn)):
    return call(service.get_fir, conn, fir_id)


@app.get("/api/links/explain")
def explain(a: str, b: str, conn=Depends(get_conn)):
    return call(service.explain_link, conn, a, b)


@app.get("/api/offenders")
def offenders(limit: int = 100, kind: str | None = None, conn=Depends(get_conn)):
    return call(service.list_offenders, conn, limit, kind)


@app.get("/api/stations")
def stations(conn=Depends(get_conn)):
    return call(service.list_stations, conn)


@app.get("/api/review")
def review(conn=Depends(get_conn)):
    return call(service.review_queue, conn)


@app.get("/api/activity")
def activity(conn=Depends(get_conn)):
    return call(service.activity, conn)


class Decision(BaseModel):
    entity_type: Literal["link", "suggestion"]
    a: str = Field(description="link: first FIR; suggestion: cluster key or label")
    b: str = Field(description="link: second FIR; suggestion: suggested FIR")
    decision: Literal["confirmed", "rejected"]
    reason: str = ""
    analyst: str = Field(min_length=1, max_length=80)
    rerun: bool = True


@app.post("/api/decisions")
def decide(d: Decision, conn=Depends(get_conn)):
    return call(service.decide, conn, d.entity_type, d.a, d.b, d.decision, d.reason, d.analyst, d.rerun)


@app.post("/api/run")
def run(conn=Depends(get_conn)):
    return call(service.run_linking, conn, actor=settings.default_actor())


@app.get("/api/llm/status")
def llm_status():
    from src.llm import ollama
    return ollama.status()


@app.get("/api/health")
def health(conn=Depends(get_conn)):
    return {"ok": True, "firs": db.count_firs(conn), "db": str(settings.db_path())}


app.mount("/static", StaticFiles(directory=DASH), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(DASH / "index.html")
