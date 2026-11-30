"""src/jobs.py — background model jobs started from the dashboard.

One job runs at a time (the GPU can only serve one model run well). A job
runs in a daemon thread with its own database connection and exposes live
progress: total, processed, accepted, rejected, the FIR being worked on and
a short log. Cancelling stops the job after the current FIR.

Jobs are kept in memory; every extraction and summary they produce is also
stored and audit-logged in the database as usual, so nothing is lost on
restart except the progress display.
"""
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone

from src import settings
from src.store import db


class JobError(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobManager:
    def __init__(self, keep: int = 20):
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}
        self._order: list[str] = []
        self._cancel: set[str] = set()
        self._keep = keep

    # ------------------------------------------------------------ queries
    def running(self) -> dict | None:
        with self._lock:
            for jid in reversed(self._order):
                j = self._jobs[jid]
                if j["status"] in ("starting", "running"):
                    return dict(j, log=list(j["log"]))
        return None

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            j = self._jobs.get(job_id)
            return dict(j, log=list(j["log"])) if j else None

    def latest(self) -> dict | None:
        with self._lock:
            if not self._order:
                return None
            j = self._jobs[self._order[-1]]
            return dict(j, log=list(j["log"]))

    def history(self) -> list[dict]:
        with self._lock:
            return [{k: v for k, v in self._jobs[j].items() if k != "log"} for j in reversed(self._order)]

    # ------------------------------------------------------------ control
    def start(self, kind: str, params: dict, target) -> dict:
        """target(conn, job_api) does the work; job_api reports progress."""
        with self._lock:
            for j in self._jobs.values():
                if j["status"] in ("starting", "running"):
                    raise JobError(f"a {j['kind']} job is already running; wait for it or cancel it")
            jid = uuid.uuid4().hex[:8]
            job = {"id": jid, "kind": kind, "params": params, "status": "starting",
                   "total": None, "processed": 0, "accepted": 0, "rejected": 0, "current": None,
                   "started_at": _now(), "finished_at": None, "seconds": None,
                   "error": None, "result": None, "log": []}
            self._jobs[jid] = job
            self._order.append(jid)
            while len(self._order) > self._keep:
                self._jobs.pop(self._order.pop(0), None)
        threading.Thread(target=self._run, args=(jid, target), daemon=True, name=f"job-{kind}-{jid}").start()
        return self.get(jid)

    def cancel(self, job_id: str) -> dict:
        with self._lock:
            j = self._jobs.get(job_id)
            if not j:
                raise JobError(f"job {job_id!r} not found")
            if j["status"] not in ("starting", "running"):
                raise JobError(f"job {job_id} is already {j['status']}")
            self._cancel.add(job_id)
            j["status_note"] = "cancelling after the current item"
            return dict(j, log=list(j["log"]))

    # ------------------------------------------------------------ worker
    def _update(self, jid: str, **kw):
        with self._lock:
            self._jobs[jid].update(kw)

    def _run(self, jid: str, target):
        t0 = time.time()
        conn = None
        try:
            conn = db.init_db(settings.db_path())
            api = _JobAPI(self, jid)
            self._update(jid, status="running")
            result = target(conn, api)
            status = "cancelled" if jid in self._cancel else "done"
            self._update(jid, status=status, result=result)
        except Exception as e:  # report every failure to the UI
            self._update(jid, status="failed", error=str(e) or type(e).__name__)
            traceback.print_exc()
        finally:
            if conn is not None:
                conn.close()
            self._update(jid, finished_at=_now(), seconds=round(time.time() - t0, 1), current=None)
            self._cancel.discard(jid)


class _JobAPI:
    """What a job's target function sees."""

    def __init__(self, mgr: JobManager, jid: str):
        self._m, self._id = mgr, jid

    def set_total(self, n: int):
        self._m._update(self._id, total=n)

    def working_on(self, label: str):
        self._m._update(self._id, current=label)

    def item_done(self, label: str, ok: bool, note: str = "", seconds: float | None = None):
        with self._m._lock:
            j = self._m._jobs[self._id]
            j["processed"] += 1
            j["accepted" if ok else "rejected"] += 1
            j["log"].append({"item": label, "ok": ok, "note": note[:200], "seconds": seconds})
            del j["log"][:-30]

    def should_stop(self) -> bool:
        return self._id in self._m._cancel


manager = JobManager()


# ---------------------------------------------------------------- job bodies

def extraction_job(n: int, model: str, attempts: int, retry_failed: bool):
    def run(conn, job: _JobAPI):
        from src import service
        from src.llm.extract import extract_one, pending_batch, _pending_view

        batch, skipped = pending_batch(conn, n, attempts, retry_failed)
        job.set_total(len(batch))
        accepted = 0
        for fid in batch:
            if job.should_stop():
                break
            job.working_on(fid)
            r = extract_one(conn, _pending_view(conn, fid), model, attempts)
            accepted += r["accepted"]
            note = "" if r["accepted"] else "; ".join(r["reasons"][:2])
            if r["accepted"] and r["attempts"] > 1:
                note = "fixed after validator feedback"
            job.item_done(fid, r["accepted"], note, r.get("seconds"))
        out = {"skipped_after_failures": skipped, "relinked": None}
        if accepted:
            job.working_on("re-linking FIRs")
            res = service.run_linking(conn, actor=f"ollama:{model}")
            out["relinked"] = {"version": res["version"], "clusters": len(res["clusters"]),
                               "links": res["links"]}
        return out
    return run


def summary_job(district: str | None, model: str):
    def run(conn, job: _JobAPI):
        from src import service
        from src.llm.summarize import summarize_station

        stations = [s for s in service.list_stations(conn) if not district or s["district"] == district]
        job.set_total(len(stations))
        for s in stations:
            if job.should_stop():
                break
            label = f"{s['station']}, {s['district']}"
            job.working_on(label)
            t0 = time.time()
            r = summarize_station(conn, s["district"], s["station"], model)
            note = r["text"][:160] if r["accepted"] else "numbers not in fact sheet: " + ", ".join(r["unmatched"])
            job.item_done(label, r["accepted"], note, round(time.time() - t0, 1))
        return {}
    return run
