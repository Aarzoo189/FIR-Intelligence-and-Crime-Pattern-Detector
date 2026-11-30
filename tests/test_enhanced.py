"""Enhanced dataset, stage 1: reproducible, valid, separate from the frozen sets, as designed."""
import collections
import csv
import json
import re

from src import settings
from src.eval import freeze
from src.eval import generate_enhanced as gen
from src.ingest.loader import load, load_gazetteer
from src.ingest.rule_extract import PHONE_RX, UPI_RX
from src.ingest.normalize import canon_phone

DIR = settings.data_dir() / gen.OUT_NAME


def _rows():
    return list(csv.DictReader(open(DIR / "answer_key" / "ground_truth.csv", encoding="utf-8")))


def _ids(path):
    text = " ".join(r["narrative"] for r in json.loads(path.read_text(encoding="utf-8")))
    return ({canon_phone(m.group(0)) for m in PHONE_RX.finditer(text)},
            {m.group(0).lower() for m in UPI_RX.finditer(text)})


def test_generator_is_deterministic():
    a, b = gen.generate(seed=5), gen.generate(seed=5)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert gen.generate(seed=6)[0] != a[0]


def test_committed_set_matches_generator():
    """enhanced_v1/ is exactly what the fixed seed produces (nobody edited it by hand)."""
    firs, truth, gangs = gen.generate()
    assert json.loads((DIR / "firs.json").read_text(encoding="utf-8")) == firs
    assert _rows() == truth
    assert json.loads((DIR / "answer_key" / "gang_profiles.json").read_text(encoding="utf-8")) == gangs


def test_set_is_valid():
    firs, rejects, _ = load(DIR / "firs.json", load_gazetteer(settings.data_dir()))
    assert rejects == [] and len(firs) == 300
    assert {r["fir_id"] for r in _rows()} == {f["id"] for f in firs}


def test_separate_from_frozen_sets():
    own = {r["fir_id"] for r in _rows()}
    for rel in ("firs.json", "heldout/firs.json"):
        other = {r["fir_id"] for r in json.loads((settings.data_dir() / rel).read_text(encoding="utf-8"))}
        assert not own & other
        (p_o, u_o), (p_e, u_e) = _ids(settings.data_dir() / rel), _ids(DIR / "firs.json")
        assert not p_o & p_e and not u_o & u_e          # no identifier is shared across datasets
    assert freeze.verify() == []                          # generating it did not touch the frozen sets


def test_composition_matches_design():
    rows = _rows()
    roles = collections.Counter(r["role"] for r in rows)
    assert roles == {"gang": 88, "background": 183, "decoy_same_name": 4, "decoy_near_phone": 3, "decoy_last4_diff": 2,
                     "decoy_last4_same": 2, "decoy_hub_upi": 6, "decoy_mo_copy": 12}
    assert all((r["group_id"] != "NONE") == (r["role"] == "gang") for r in rows)
    sizes = collections.Counter(r["group_id"] for r in rows if r["group_id"] != "NONE")
    gangs = json.loads((DIR / "answer_key" / "gang_profiles.json").read_text(encoding="utf-8"))
    assert len(gangs) == 14 and set(sizes) == {g["group_id"] for g in gangs}
    assert {g["pattern"] for g in gangs} == {"chain_mixed", "partial", "mule", "person_only", "multicrime",
                                             "vehicle", "split_geo", "longspan", "overlap_pair"}
    # the overlap pair really is two gangs with the same wording and districts
    a, b = [g for g in gangs if g["pattern"] == "overlap_pair"]
    assert a["slots"] == b["slots"] and a["districts"] == b["districts"] and a["phones"] != b["phones"]
    # the multi-crime gang spans two crime types
    multi = next(g["group_id"] for g in gangs if g["pattern"] == "multicrime")
    assert len({r["crime_type"] for r in rows if r["group_id"] == multi}) == 2


def test_hub_upi_decoys_span_three_crime_types():
    rows = [r for r in _rows() if r["role"] == "decoy_hub_upi"]
    assert len({r["crime_type"] for r in rows}) == 3


def test_generator_refuses_frozen_locations():
    import pytest
    with pytest.raises(freeze.FrozenDatasetError):
        gen.write(settings.data_dir() / "heldout")


def test_vehicle_plate_matches_the_gang_last_four():
    gang = next(g for g in json.loads((DIR / "answer_key" / "gang_profiles.json").read_text(encoding="utf-8"))
                if g["pattern"] == "vehicle")
    assert re.sub(r"\D", "", gang["plate"]).endswith(gang["vehicle_last4"])


def test_same_name_decoys_really_share_a_name():
    firs = {f["fir_id"]: f for f in json.loads((DIR / "firs.json").read_text(encoding="utf-8"))}
    group = {r["fir_id"]: r["group_id"] for r in _rows()}
    for r in _rows():
        if r["role"] != "decoy_same_name":
            continue
        a = firs[r["fir_id"]]["accused"][0]
        twins = [x for k, f in firs.items() if group[k] != "NONE" for x in f["accused"] if x["name"] == a["name"]]
        assert twins and all(x["father_name"] != a["father_name"] for x in twins)
