import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    """A fully built store (ingest + baseline + run v1 + eval) in a temp file."""
    path = tmp_path / "fir_intel.db"
    monkeypatch.setenv("FIR_INTEL_DB", str(path))
    # The regression numbers are pinned to the original keyword-rule classifier;
    # tests of the trained classifier opt in with the `ml_db` fixture.
    monkeypatch.setenv("FIR_INTEL_CRIME_CLASSIFIER", "rules")
    from src.pipeline import run
    out = run(db_path=path, quiet=True)
    from src.store import db
    conn = db.init_db(path)
    yield conn, out
    conn.close()


@pytest.fixture()
def empty_conn():
    from src.store import db
    conn = db.init_db(":memory:")
    yield conn
    conn.close()


@pytest.fixture()
def ml_db(tmp_path, monkeypatch):
    """Like fresh_db, but with the trained crime classifier and link model active."""
    path = tmp_path / "fir_intel.db"
    monkeypatch.setenv("FIR_INTEL_DB", str(path))
    monkeypatch.setenv("FIR_INTEL_CRIME_CLASSIFIER", "ml")
    from src.pipeline import run
    out = run(db_path=path, quiet=True)
    from src.store import db
    conn = db.init_db(path)
    yield conn, out
    conn.close()
