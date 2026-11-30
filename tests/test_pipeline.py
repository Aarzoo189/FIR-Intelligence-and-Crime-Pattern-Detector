"""End-to-end: baseline numbers, store behaviour, LLM workflow, decisions, summaries."""
import re
from pathlib import Path

from src import service
from src.pipeline import run
from src.store import db


def test_baseline_matches_original_prototype(fresh_db):
    _, out = fresh_db
    snap, ev = out["snapshot"], out["eval"]
    # 64: one name-only pair whose fathers differ stopped counting as evidence
    assert snap["link_counts"] == {"total": 64, "strong": 39, "review": 24, "weak": 1}
    assert len(snap["clusters"]) == 10 and len(snap["offenders"]) == 17
    assert ev["gangs_recovered"] == 10 and ev["none_in_clusters"] == 0
    assert ev["auto"]["precision"] == 1.0
    assert (ev["gang_firs_linked"], ev["gang_firs_total"]) == (44, 74)
    assert ev["crime_type_correct"] == 199
    assert (ev["suggestions_correct"], ev["suggestions_total"]) == (10, 17)


def test_rerun_keeps_status_and_does_not_reseed(fresh_db, tmp_path):
    conn, _ = fresh_db
    fid = db.firs_by_status(conn, "awaiting_extraction", 1)[0]["fir_id"]
    db.set_fir_status(conn, fid, "extracted", "test")
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    out = run(db_path=path, quiet=True)
    assert out["ingest"]["new"] == 0
    assert db.get_raw_fir(conn, fid)["_status"] == "extracted"          # old bug: reset to awaiting
    assert conn.execute("SELECT COUNT(*) FROM extractions").fetchone()[0] == 200  # no reseed
    assert conn.execute("SELECT COUNT(DISTINCT version) FROM links").fetchone()[0] == 2  # insert-only


def test_llm_sees_pending_firs_after_baseline(fresh_db):
    conn, _ = fresh_db
    assert len(service.get_pending_firs(conn, 50)) == 50  # old bug: 0 after first run


def _llm_payload_for(conn, fir_id):
    """A correct extraction built from the narrative, as the LLM would."""
    raw = db.get_raw_fir(conn, fir_id)
    from src.engine.seed_baseline import baseline_payload
    from src.ingest.normalize import normalize_fir
    return raw, baseline_payload(normalize_fir(raw))


def test_llm_extraction_flow(fresh_db):
    conn, _ = fresh_db
    fid = service.get_pending_firs(conn, 1)[0]["fir_id"]
    raw, payload = _llm_payload_for(conn, fid)

    bad = {**payload, "identifiers": {**payload["identifiers"], "phones": ["9999999999"]}}
    r = service.submit_extraction(conn, fid, bad)
    assert not r["accepted"] and any("does not appear" in x for x in r["reasons"])

    good = {**payload, "crime_type_conf": 0.9, "mo_slots": {}}
    r = service.submit_extraction(conn, fid, good)
    assert r["accepted"], r
    assert db.get_raw_fir(conn, fid)["_status"] == "extracted"
    assert fid not in [f["fir_id"] for f in service.get_pending_firs(conn, 50)]
    assert not service.submit_extraction(conn, fid, good)["accepted"]           # needs force
    assert service.submit_extraction(conn, fid, good, force=True)["accepted"]

    res = service.run_linking(conn)
    assert res["extraction_stages"].get(service.LLM_STAGE) == 1
    assert service.get_fir(conn, fid)["extraction_stage"] == service.LLM_STAGE


def test_llm_named_accused_feeds_linking(fresh_db):
    """A person the LLM finds in two narratives links those FIRs (old bug: people were ignored)."""
    conn, _ = fresh_db
    snap = service.snapshot(conn)
    # two unclustered FIRs whose narratives open with the same word; use that
    # word as the "name" so the quote genuinely contains it
    import collections
    by_word = collections.defaultdict(list)
    for f in snap["firs"]:
        if not f["cluster"]:
            by_word[f["narrative"].split()[0].strip(".,")].append(f)
    word, group = next((w, g) for w, g in by_word.items() if len(g) >= 2 and len(w) > 2)
    a, b = group[0], group[1]
    for f in (a, b):
        _, p = _llm_payload_for(conn, f["id"])
        quote = " ".join(f["narrative"].split()[0:3])
        p["people"] = [{"name": word, "alias": None, "father_name": None, "role": "accused", "quote": quote}]
        r = service.submit_extraction(conn, f["id"], p)
        assert r["accepted"], r
    service.run_linking(conn)
    ex = service.explain_link(conn, a["id"], b["id"])
    assert ex["linked"] and any(e["feature"] == "person_name" for e in ex["evidence"])


def test_confirm_and_reject_suggestions(fresh_db):
    conn, _ = fresh_db
    q = service.review_queue(conn)
    s1, s2 = q["suggestions"][0], q["suggestions"][1]
    service.decide(conn, "suggestion", s1["cluster_key"], s1["fir"], "confirmed", "same MO", "Insp. Test", rerun=True)
    service.decide(conn, "suggestion", s2["cluster_key"], s2["fir"], "rejected", "different gang", "Insp. Test", rerun=True)
    snap = service.snapshot(conn)
    joined = next(c for c in snap["clusters"] if s1["fir"] in c["firs"])
    assert joined["key"] == s1["cluster_key"]                                         # stable key
    assert not any(s["fir"] == s2["fir"] for c in snap["clusters"] for s in c["suggested"])
    q2 = service.review_queue(conn)
    assert {s["fir"] for s in q2["suggestions"]}.isdisjoint({s1["fir"], s2["fir"]})


def test_reject_review_link(fresh_db):
    conn, _ = fresh_db
    l = service.review_queue(conn)["links"][0]
    service.decide(conn, "link", l["a"], l["b"], "rejected", "coincidence", "Insp. Test", rerun=True)
    ex = service.explain_link(conn, l["a"], l["b"])
    assert not ex["linked"] and ex.get("suppressed")


def test_summary_number_guard(fresh_db):
    conn, _ = fresh_db
    s = service.list_stations(conn)[0]
    ok = service.submit_summary(conn, s["district"], s["station"],
                                f"{s['station']} logged {s['total']} FIRs; losses were Rs {s['loss_inr']:,}.")
    assert ok["accepted"]
    bad = service.submit_summary(conn, s["district"], s["station"], f"{s['station']} logged {s['total'] + 13} FIRs.")
    assert not bad["accepted"] and str(s["total"] + 13) in bad["unmatched_numbers"]
    assert service.station_fact_sheet(conn, s["district"], s["station"])["summary_source"] == "llm"


def test_template_summary_uses_real_date_range(fresh_db):
    conn, _ = fresh_db
    s = service.list_stations(conn)[0]
    assert "between July 2024 and June 2025" in s["summary"]


def test_answer_key_only_read_by_eval():
    """Rule 1: nothing outside src/eval references the answer key."""
    src = Path(__file__).resolve().parents[1] / "src"
    offenders = []
    for p in src.rglob("*"):
        if p.suffix not in {".py", ".js", ".html", ".sql"} or "eval" in p.relative_to(src).parts:
            continue
        if re.search(r"answer_key|ground_truth|gang_profiles", p.read_text(encoding="utf-8")):
            offenders.append(str(p.relative_to(src)))
    assert offenders == []
