"""engine/summary_check.py — reject station summaries with invented numbers.

Every number in an LLM-written summary must be a figure the engine computed
for that station: a count, a total, a loss, a spike baseline, a month's
count, a year in the data range, a victim-group count, a crime-mix count, or
a percentage of the station total that rounds correctly.
"""
import re

_NUM = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?%?")


def allowed_numbers(sheet: dict) -> set[str]:
    vals: set[float] = {sheet["total"], sheet["loss_inr"], sheet.get("clustered_firs", 0)}
    vals.update(sheet["series"])
    vals.update(sheet["mix"].values())
    vals.update(sheet["victims"].values())
    for sp in sheet["spikes"]:
        vals.update([sp["count"], sp["baseline"]])
    for m in sheet["months"]:
        vals.add(int(m[:4]))
    vals.add(len(sheet["months"]))
    out = {_canon(str(v)) for v in vals}
    # percentages of the station total
    if sheet["total"]:
        for v in list(sheet["mix"].values()) + list(sheet["victims"].values()) + [sheet.get("clustered_firs", 0)]:
            pct = 100 * v / sheet["total"]
            out.update({f"{round(pct)}%", f"{round(pct, 1)}%"})
    return out


def _canon(s: str) -> str:
    s = s.replace(",", "")
    if s.endswith("%"):
        return s
    try:
        f = float(s)
        return str(int(f)) if f == int(f) else str(f)
    except ValueError:
        return s


def check_summary(text: str, sheet: dict) -> tuple[bool, list[str]]:
    if not text or not text.strip():
        return False, ["summary is empty"]
    allowed = allowed_numbers(sheet)
    bad = []
    for m in _NUM.finditer(text):
        tok = m.group(0).rstrip(",")
        c = _canon(tok)
        if c.endswith("%"):
            ok = c in allowed or _canon(c[:-1]) + "%" in allowed
        else:
            ok = c in allowed
        if not ok:
            bad.append(tok)
    return not bad, bad
