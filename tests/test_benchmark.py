"""Frozen datasets and the separate evaluation command."""
import json
import shutil

import pytest

from src import settings
from src.eval import benchmark, freeze


def test_frozen_datasets_are_intact():
    """200 development FIRs and 124 held-out FIRs, with their answer keys, match the manifest."""
    assert freeze.verify() == []


def test_tampering_is_detected(tmp_path):
    root = tmp_path / "data"
    shutil.copytree(settings.data_dir(), root)
    assert freeze.verify(root) == []
    path = root / "heldout" / "firs.json"
    path.write_text(path.read_text(encoding="utf-8").replace("Agra", "Agrra", 1), encoding="utf-8")
    problems = freeze.verify(root)
    assert any("heldout/firs.json" in p for p in problems)
    # a changed answer key is caught too
    key = root / "answer_key" / "ground_truth.csv"
    key.write_text(key.read_text(encoding="utf-8").replace("NONE", "G01", 1), encoding="utf-8")
    assert any("ground_truth.csv" in p for p in freeze.verify(root))


def test_line_endings_do_not_matter(tmp_path):
    """A Windows (CRLF) checkout hashes the same as a Linux (LF) one."""
    root = tmp_path / "data"
    shutil.copytree(settings.data_dir(), root)
    p = root / "firs.json"
    p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert freeze.verify(root) == []


def test_generator_cannot_overwrite_frozen_heldout():
    from src.eval.generate_heldout import write
    with pytest.raises(freeze.FrozenDatasetError):
        write(settings.data_dir() / "heldout")


def test_generator_can_still_write_elsewhere(tmp_path):
    from src.eval.generate_heldout import write
    assert (write(tmp_path / "scratch") / "firs.json").exists()


def test_benchmark_reproduces_committed_baseline(tmp_path, monkeypatch, capsys):
    """Scores today equal the saved baseline: the tool and the data have not drifted."""
    baseline = benchmark.BASELINE_DIR / "baseline.json"
    assert baseline.exists(), "run `python -m src.eval --save` once to create the baseline"
    monkeypatch.setattr(settings, "db_path", lambda: tmp_path / "must_not_be_used.db")
    code = benchmark.main(["--compare", str(baseline)])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "WORSE" not in out and "better" not in out
    assert not (tmp_path / "must_not_be_used.db").exists()      # scratch databases only


def test_baseline_guarantees_hold():
    saved = json.loads((benchmark.BASELINE_DIR / "baseline.json").read_text(encoding="utf-8"))
    assert saved["results"]["development"]["rules"]["metrics"]["n"] == 200
    assert saved["results"]["heldout"]["rules"]["metrics"]["n"] == 124
    for ds in ("development", "heldout"):
        for mode in ("rules", "ml"):
            m = saved["results"][ds][mode]["metrics"]
            assert m["none_in_clusters"] == 0 and m["auto"]["precision"] == 1.0


def test_compare_flags_regressions():
    base = {"results": {"heldout": {"rules": {"metrics": {
        "n": 124, "crime_type_accuracy": 0.9, "auto": {"precision": 1.0, "recall": 0.2, "f1": 0.3},
        "with_suggestions": {"precision": 0.8, "recall": 0.4, "f1": 0.5}, "gangs_recovered": 6,
        "gang_firs_linked": 20, "suggestions_correct": 8, "none_in_clusters": 0}}}}}
    worse = json.loads(json.dumps(base))
    worse["results"]["heldout"]["rules"]["metrics"]["none_in_clusters"] = 2
    worse["results"]["heldout"]["rules"]["metrics"]["auto"]["recall"] = 0.3
    text, regressed = benchmark.compare(base, worse)
    assert regressed and "WORSE" in text and "better" in text
    assert benchmark.compare(base, base)[1] is False
