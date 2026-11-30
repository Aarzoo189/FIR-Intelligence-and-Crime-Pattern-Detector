"""Enhanced dataset, stage 2: same cases and labels as stage 1, with damaged data."""
import csv
import json
import re

from src import settings
from src.eval import freeze
from src.eval import generate_imperfect as gen
from src.ingest.loader import load, load_gazetteer

SRC = settings.data_dir() / gen.SOURCE_NAME
DIR = settings.data_dir() / gen.OUT_NAME


def _firs(path):
    return json.loads((path / "firs.json").read_text(encoding="utf-8"))


def test_committed_set_matches_generator():
    firs, rows = gen.generate(_firs(SRC))
    assert _firs(DIR) == firs
    logged = list(csv.DictReader(open(DIR / "answer_key" / "imperfections.csv", encoding="utf-8")))
    assert logged == [{k: str(v) for k, v in r.items()} for r in rows]


def test_labels_and_ids_unchanged():
    for name in ("ground_truth.csv", "gang_profiles.json"):
        assert (DIR / "answer_key" / name).read_bytes() == (SRC / "answer_key" / name).read_bytes()
    assert [f["fir_id"] for f in _firs(DIR)] == [f["fir_id"] for f in _firs(SRC)]


def test_still_loads_without_rejects():
    firs, rejects, _ = load(DIR / "firs.json", load_gazetteer(settings.data_dir()))
    assert rejects == [] and len(firs) == 300
    assert freeze.verify() == []


def test_every_kind_of_imperfection_is_present():
    rows = list(csv.DictReader(open(DIR / "answer_key" / "imperfections.csv", encoding="utf-8")))
    assert {r["imperfection"] for r in rows} == set(gen.RATES)


def test_restyled_identifiers_keep_their_digits():
    """Formats change, the underlying number does not (masked phones are the deliberate exception)."""
    r = __import__("random").Random(1)
    for _ in range(50):
        assert re.sub(r"\D", "", gen.restyle_phone(r, "+91 98765 43210"))[-10:] == "9876543210"
        assert re.sub(r"[^A-Z0-9]", "", gen.restyle_plate(r, "UP-80-ZT-5825").upper()) == "UP80ZT5825"
        assert re.sub(r"\s|\(at\)", lambda m: "@" if m.group(0) == "(at)" else "",
                      gen.restyle_upi(r, "desk.88@ybl")).lower() == "desk.88@ybl"
        assert "5825" in gen.restyle_ending(r, "5825")
