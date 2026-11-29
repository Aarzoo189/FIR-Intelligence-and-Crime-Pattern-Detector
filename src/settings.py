"""src/settings.py — paths and environment configuration.

Reads an optional `.env` file in the project root (KEY=VALUE lines, no
dependency on python-dotenv). Environment variables win over the file.

    FIR_INTEL_DB     path to the SQLite database   (default: <root>/fir_intel.db)
    FIR_INTEL_DATA   path to the data directory    (default: <root>/src/data)
    FIR_INTEL_ACTOR  analyst name used by the API  (default: analyst)
"""
import os
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SRC_DIR.parent


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(PROJECT_ROOT / ".env")


def _resolve(value: str | None, default: Path) -> Path:
    if not value:
        return default
    p = Path(value)
    return p if p.is_absolute() else (PROJECT_ROOT / p)


def db_path() -> Path:
    """Database path, read at call time so tests can override FIR_INTEL_DB."""
    return _resolve(os.environ.get("FIR_INTEL_DB"), PROJECT_ROOT / "fir_intel.db")


def data_dir() -> Path:
    return _resolve(os.environ.get("FIR_INTEL_DATA"), SRC_DIR / "data")


def default_actor() -> str:
    return os.environ.get("FIR_INTEL_ACTOR", "analyst")
