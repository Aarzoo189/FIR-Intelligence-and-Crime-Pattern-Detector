"""llm/summarize.py — station summaries with a local Ollama model.

The prompt lives in src/prompts/station_summary.md.

The model only sees the station's computed fact sheet. service.submit_summary
rejects any number not in that sheet; the model then gets the offending
numbers back and one chance to fix them. If it still fails, the template
summary stays in place.
"""
import json

from src import service
from src.llm import ollama


SCHEMA = {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]}


def _sheet_for_model(s: dict) -> dict:
    return {
        "station": s["station"], "district": s["district"], "total": s["total"],
        "period": f"{s['months'][0]} to {s['months'][-1]}",
        "mix": s["mix"], "spikes": s["spikes"], "clustered_firs": s["clustered_firs"],
        "loss_inr": s["loss_inr"], "top_victim_groups": s["victims"],
    }


def summarize_station(conn, district: str, station: str, model: str | None = None, max_attempts: int = 2) -> dict:
    model = model or ollama.default_model()
    actor = f"ollama:{model}"
    sheet = service.station_fact_sheet(conn, district, station)
    messages = [{"role": "system", "content": ollama.load_prompt("station_summary.md")},
                {"role": "user", "content": json.dumps(_sheet_for_model(sheet), ensure_ascii=False)}]
    res = {"district": district, "station": station, "accepted": False, "attempts": 0}
    for attempt in range(1, max_attempts + 1):
        res["attempts"] = attempt
        out, raw = ollama.chat_json(model, messages, SCHEMA)
        text = (out.get("summary") or "").strip()
        r = service.submit_summary(conn, district, station, text, actor=actor)
        res.update(text=text, accepted=r["accepted"], unmatched=r.get("unmatched_numbers", []))
        if r["accepted"]:
            break
        messages += [{"role": "assistant", "content": raw},
                     {"role": "user", "content": f"Rejected: these numbers are not in the fact sheet: "
                      f"{', '.join(res['unmatched'])}. Rewrite the summary using only numbers that appear in it."}]
    return res


def summarize_all(conn, district: str | None = None, model: str | None = None, on_result=None,
                  on_batch=None, should_stop=None) -> dict:
    stations = [s for s in service.list_stations(conn) if not district or s["district"] == district]
    if on_batch:
        on_batch(len(stations))
    results = []
    for s in stations:
        if should_stop and should_stop():
            break
        r = summarize_station(conn, s["district"], s["station"], model)
        results.append(r)
        if on_result:
            on_result(r)
    return {"processed": len(results), "accepted": sum(r["accepted"] for r in results), "results": results}
