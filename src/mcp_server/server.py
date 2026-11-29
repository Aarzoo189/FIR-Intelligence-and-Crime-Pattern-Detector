"""mcp_server/server.py — FIR Intelligence MCP server: Bob's only door to the data.

    python -m src.mcp_server.server        (stdio transport)

Read tools are open. Write tools are validated (engine.validator,
engine.summary_check) and audit-logged. No tool can reach the answer key.
All logic lives in src/service.py; this file only adapts it to MCP.
Never print to stdout here: stdout is the MCP channel.
"""
import functools
import sys
import traceback
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src import service, settings  # noqa: E402
from src.store import db  # noqa: E402

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

mcp = _Server("fir-intel")
ACTOR = "bob"


def tool(fn):
    """Open a connection per call; turn every failure into {'error': ...}."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            conn = db.init_db(settings.db_path())
            try:
                return fn(conn, *args, **kwargs)
            finally:
                conn.close()
        except service.ServiceError as e:
            return {"error": str(e)}
        except Exception as e:  # pragma: no cover
            print(traceback.format_exc(), file=sys.stderr)
            return {"error": f"{type(e).__name__}: {e}"}

    # Hide the injected `conn` parameter from the MCP schema
    import inspect
    sig = inspect.signature(fn)
    wrapper.__signature__ = sig.replace(parameters=list(sig.parameters.values())[1:])
    return mcp.tool()(wrapper)


# ---------------------------------------------------------------- read tools

@tool
def get_reference(conn) -> dict:
    """Crime taxonomy, MO slots per crime type, extraction schema, stoplist and the
    validation rules. Call once at the start of every extraction session."""
    return service.get_reference()


@tool
def get_pending_firs(conn, n: int = 10) -> list | dict:
    """Up to n (max 50) FIRs Bob has not extracted yet, with narrative and the
    structured accused field (unknown names already set to null)."""
    return service.get_pending_firs(conn, n)


@tool
def get_fir(conn, fir_id: str) -> dict:
    """One FIR with its current extraction, cluster, links and extraction history."""
    return service.get_fir(conn, fir_id)


@tool
def search_firs(conn, district: str | None = None, station: str | None = None, crime_type: str | None = None,
                date_from: str | None = None, date_to: str | None = None, text: str | None = None,
                limit: int = 20) -> dict:
    """Search FIRs (summaries only). Dates are YYYY-MM-DD. `text` matches narrative,
    FIR id, phones and UPI IDs."""
    return service.search_firs(conn, district, station, crime_type, date_from, date_to, text, limit=limit)


@tool
def list_clusters(conn) -> list | dict:
    """Gang clusters from the latest engine run, with stable keys and suggestions."""
    return service.list_clusters(conn)


@tool
def explain_link(conn, fir_a: str, fir_b: str) -> dict:
    """Score, tier and every evidence feature linking two FIRs."""
    return service.explain_link(conn, fir_a, fir_b)


@tool
def list_offenders(conn, limit: int = 20) -> list | dict:
    """Repeat-offender signals (phones, UPI IDs, vehicles, persons in 2+ FIRs of a gang)."""
    return service.list_offenders(conn, limit)


@tool
def station_fact_sheet(conn, district: str, station: str) -> dict:
    """Computed figures for one police station. A summary may only use these numbers."""
    return service.station_fact_sheet(conn, district, station)


@tool
def get_review_queue(conn) -> dict:
    """Review-tier links and cluster suggestions waiting for an investigator."""
    return service.review_queue(conn)


# ---------------------------------------------------------------- write tools

@tool
def submit_extraction(conn, fir_id: str, data: dict, force: bool = False) -> dict:
    """Validate and store Bob's extraction for one FIR. On rejection, `reasons`
    lists every problem; fix them all and resubmit once."""
    return service.submit_extraction(conn, fir_id, data, actor=ACTOR, force=force)


@tool
def run_linking(conn) -> dict:
    """Re-run linking and clustering on the latest accepted extractions and decisions."""
    return service.run_linking(conn, actor=ACTOR)


@tool
def submit_summary(conn, district: str, station: str, text: str) -> dict:
    """Store a station summary. Rejected if it contains any number that is not in
    station_fact_sheet() for that station."""
    return service.submit_summary(conn, district, station, text, actor=ACTOR)


@tool
def review_suggestion(conn, cluster: str, fir_id: str, decision: str, reason: str = "") -> dict:
    """Record a decision ('confirmed' or 'rejected') on a cluster suggestion on behalf of
    the investigator who asked for it. Applied on the next run_linking()."""
    return service.decide(conn, "suggestion", cluster, fir_id, decision, reason, analyst=f"{ACTOR} (relayed)")


if __name__ == "__main__":
    try:
        c = db.init_db(settings.db_path())
        if db.count_firs(c) == 0:
            print(f"WARNING: no FIRs in {settings.db_path()}. Run `python -m src.pipeline` first.", file=sys.stderr)
        c.close()
    except Exception as e:
        print(f"ERROR: cannot open {settings.db_path()}: {e}", file=sys.stderr)
        sys.exit(1)
    mcp.run()
