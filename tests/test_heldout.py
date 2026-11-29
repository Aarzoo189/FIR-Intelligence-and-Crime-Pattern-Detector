"""Held-out test set: reproducible, valid, and scored with its own answer key."""
import csv
import json

from src.eval import generate_heldout as gen
from src.eval.harness import evaluate
from src.ingest.loader import load, load_gazetteer
from src.settings import data_dir
from src.store import db


def test_generator_is_deterministic():
    a, b = gen.generate(seed=7), gen.generate(seed=7)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert gen.generate(seed=8)[0] != a[0]


def test_committed_heldout_matches_generator():
    """src/data/heldout/firs.json is exactly what the fixed seed produces (nobody edited it by hand)."""
    firs, truth, gangs = gen.generate()
    on_disk = json.loads((data_dir() / "heldout" / "firs.json").read_text(encoding="utf-8"))
    assert on_disk == firs


def test_heldout_set_is_valid_and_separate(tmp_path):
    out = gen.write(tmp_path / "heldout")
    firs, rejects, _ = load(out / "firs.json", load_gazetteer(data_dir()))
    assert rejects == [] and len(firs) == 124
    ids = {f["id"] for f in firs}
    dev_ids = {r["fir_id"] for r in json.loads((data_dir() / "firs.json").read_text(encoding="utf-8"))}
    assert not ids & dev_ids
    gt = list(csv.DictReader(open(out / "answer_key" / "ground_truth.csv", encoding="utf-8")))
    assert {r["fir_id"] for r in gt} == ids
    gangs = json.loads((out / "answer_key" / "gang_profiles.json").read_text(encoding="utf-8"))
    assert len(gangs) == 8 and sum(r["group_id"] != "NONE" for r in gt) >= 40
    # the spoofed hub number appears in unrelated FIRs of three crime types
    text = " ".join(f["narrative"] for f in firs)
    assert "@axisbank" in text or "@hdfcbank" in text or "@sbi" in text or "@kotak" in text


def test_heldout_scoring_rules_only(tmp_path, monkeypatch):
    out = gen.write(tmp_path / "heldout")
    path = tmp_path / "heldout.db"
    monkeypatch.setenv("FIR_INTEL_DB", str(path))
    from src.pipeline import run
    snap = run(db_path=path, firs_path=out / "firs.json", do_eval=False, quiet=True)["snapshot"]
    ev = evaluate(snap, out)
    assert ev["n"] == 124 and ev["gangs_total"] == 8
    # the headline guarantee must hold on unseen data: no unrelated FIR is pulled into a gang
    assert ev["none_in_clusters"] == 0 and ev["auto"]["precision"] == 1.0


def test_eval_scores_are_kept_per_dataset(empty_conn):
    db.save_eval(empty_conn, 1, {"dataset": "heldout", "mode": "rules", "n": 1})
    db.save_eval(empty_conn, 2, {"dataset": "heldout", "mode": "rules+llm (m)", "n": 2})
    db.save_eval(empty_conn, 3, {"n": 3})
    assert db.latest_eval(empty_conn)["n"] == 3
    assert db.latest_eval(empty_conn, "heldout", "rules")["n"] == 1
    assert db.latest_eval(empty_conn, "heldout", "rules+llm*")["n"] == 2
