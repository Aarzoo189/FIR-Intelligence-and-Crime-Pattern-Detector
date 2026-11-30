"""Independent test set of unseen crime patterns: reproducible, valid, separate, as designed."""
import collections
import csv
import json
import re

from src import settings
from src.eval import generate_unseen as gen
from src.ingest.loader import load, load_gazetteer

DIR = settings.data_dir() / gen.OUT_NAME


def _firs(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _rows():
    return list(csv.DictReader(open(DIR / "answer_key" / "ground_truth.csv", encoding="utf-8")))


def test_committed_set_matches_generator():
    """Nobody edited the set, or the generator, after it was scored."""
    firs, truth, gangs = gen.generate()
    assert _firs(DIR / "firs.json") == firs
    assert _rows() == truth
    assert _firs(DIR / "answer_key" / "gang_profiles.json") == gangs


def test_set_is_valid():
    firs, rejects, _ = load(DIR / "firs.json", load_gazetteer(settings.data_dir()))
    assert rejects == [] and len(firs) == 200 == len({f["id"] for f in firs})
    assert {r["fir_id"] for r in _rows()} == {f["id"] for f in firs}


def test_no_identifier_shared_with_other_sets():
    def ids(path):
        text = " ".join(f["narrative"] for f in _firs(path))
        digits = {re.sub(r"\D", "", m)[-10:] for m in re.findall(r"(?:\+91[- ]?)?[6-9]\d{2}[ ]?\d{2}[ ]?\d[ ]?\d{4}\b", text)}
        return {f["fir_id"] for f in _firs(path)}, digits, set(re.findall(r"[\w.]+@\w+", text)) - {"rechargehub@paytm"}
    own = ids(DIR / "firs.json")
    for rel in ("firs.json", "heldout/firs.json", "enhanced_v1/firs.json"):
        other = ids(settings.data_dir() / rel)
        assert all(not a & b for a, b in zip(own, other)), rel


def test_composition_matches_design():
    rows = _rows()
    assert collections.Counter(r["role"] for r in rows if r["role"].startswith("decoy")) == {
        "decoy_official_number": 6, "decoy_recycled_number": 4, "decoy_merchant_upi": 4,
        "decoy_common_alias": 3, "decoy_namesake": 3}
    assert all((r["group_id"] != "NONE") == (r["role"] == "gang") for r in rows)
    gangs = _firs(DIR / "answer_key" / "gang_profiles.json")
    assert [g["pattern"] for g in gangs] == ["phone_handover", "bank_account", "call_handle", "alias_only",
                                             "escalation", "name_forms", "marked_man", "record_phone"]
    sizes = collections.Counter(r["group_id"] for r in rows if r["role"] == "gang")
    assert [sizes[g["group_id"]] for g in gangs] == [7, 6, 6, 5, 9, 5, 6, 6]
