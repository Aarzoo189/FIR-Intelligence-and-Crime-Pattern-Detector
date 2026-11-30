"""api/main.py — FastAPI backend for the investigator dashboard.

    uvicorn src.api.main:app --reload        -> http://localhost:8000
"""
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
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


@app.get("/api/identifiers/excluded")
def excluded(conn=Depends(get_conn)):
    return call(service.excluded_identifiers, conn)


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
    entity_type: Literal["link", "suggestion", "identifier"]
    a: str = Field(description="link: first FIR; suggestion: cluster key or label; identifier: 'phone' or 'upi'")
    b: str = Field(description="link: second FIR; suggestion: suggested FIR; identifier: its value")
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


# ---------------------------------------------------------------- tool operations

@app.get("/api/system")
def system(conn=Depends(get_conn)):
    from src.jobs import manager
    return {**call(service.system_status, conn), "job": manager.running() or manager.latest()}


class ExtractJob(BaseModel):
    n: int = Field(10, ge=1, le=5000)
    model: str | None = None
    attempts: int = Field(2, ge=1, le=3)
    retry_failed: bool = False


class SummaryJob(BaseModel):
    district: str | None = None
    model: str | None = None


def _require_model(model: str | None) -> str:
    from src.llm import ollama
    st = ollama.status()
    model = model or st["model"]
    if not st["reachable"]:
        raise HTTPException(503, detail="Ollama is not running. Start the Ollama app (or run `ollama serve`) and try again.")
    if model not in st["models"] and f"{model}:latest" not in st["models"]:
        raise HTTPException(400, detail=f"Model {model!r} is not downloaded. Run: ollama pull {model}")
    return model


def _start(kind: str, params: dict, target):
    from src.jobs import JobError, manager
    try:
        return manager.start(kind, params, target)
    except JobError as e:
        raise HTTPException(409, detail=str(e))


@app.post("/api/jobs/extract")
def start_extract(j: ExtractJob):
    from src.jobs import extraction_job
    model = _require_model(j.model)
    return _start("extract", {**j.model_dump(), "model": model},
                  extraction_job(j.n, model, j.attempts, j.retry_failed))


@app.post("/api/jobs/summarize")
def start_summarize(j: SummaryJob):
    from src.jobs import summary_job
    model = _require_model(j.model)
    return _start("summarize", {**j.model_dump(), "model": model}, summary_job(j.district or None, model))


@app.get("/api/jobs")
def jobs():
    from src.jobs import manager
    return manager.history()


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    from src.jobs import manager
    j = manager.get(job_id)
    if not j:
        raise HTTPException(404, detail=f"job {job_id!r} not found")
    return j


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    from src.jobs import JobError, manager
    try:
        return manager.cancel(job_id)
    except JobError as e:
        raise HTTPException(409, detail=str(e))


@app.get("/api/models")
def models():
    return service._models_summary()


@app.get("/api/form-reference")
def form_reference():
    return service.form_reference()


@app.get("/api/firs-next-id")
def next_id(district: str, station: str, date: str = "", conn=Depends(get_conn)):
    return {"fir_id": service.next_fir_id(conn, district, station, date)}


class FirImport(BaseModel):
    firs: list
    relink: bool = True
    analyst: str = Field("analyst", max_length=80)


@app.post("/api/firs/import")
def import_firs(body: FirImport, conn=Depends(get_conn)):
    from src.jobs import manager
    if manager.running():
        raise HTTPException(409, detail="A model job is running; add FIRs after it finishes.")
    return call(service.import_firs, conn, body.firs, body.relink, body.analyst or "analyst")


@app.get("/api/health")
def health(conn=Depends(get_conn)):
    return {"ok": True, "firs": db.count_firs(conn), "db": str(settings.db_path())}


app.mount("/static", StaticFiles(directory=DASH), name="static")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    # The page declares an inline icon; answer browsers that still ask for /favicon.ico.
    return Response(status_code=204)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(DASH / "index.html")
