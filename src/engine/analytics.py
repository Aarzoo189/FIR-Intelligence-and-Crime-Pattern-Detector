"""engine/analytics.py — station crime series, Poisson spikes, narration.

narrate() only uses figures already in the fact sheet, so a template summary
can never contain an invented number.
"""
import collections
from datetime import datetime

from scipy.stats import poisson


def _month_label(m: str) -> str:
    return datetime.strptime(m, "%Y-%m").strftime("%B %Y")


def analytics(firs: list[dict]) -> tuple[list[str], list[dict]]:
    months = sorted({f["occurred"][:7] for f in firs})
    groups = collections.defaultdict(list)
    for f in firs:
        groups[(f["district"], f["station"])].append(f)

    out = []
    for (dist, stn), fs in sorted(groups.items()):
        cnt = collections.Counter(f["occurred"][:7] for f in fs)
        series = [cnt.get(m, 0) for m in months]
        spikes = []
        for i, c in enumerate(series):
            others = series[:i] + series[i + 1:]
            lam = max(sum(others) / len(others), 0.25) if others else 0.25
            pv = 1 - poisson.cdf(c - 1, lam) if c else 1
            if c >= 3 and pv < 0.05:
                spikes.append({"month": months[i], "count": c, "baseline": round(lam, 2), "p": round(float(pv), 4)})
        out.append({
            "district": dist,
            "station": stn,
            "months": months,
            "series": series,
            "total": len(fs),
            "spikes": spikes,
            "mix": dict(collections.Counter(f["crime_type"] for f in fs).most_common()),
            "loss_inr": sum(f["property"].get("value_inr") or 0 for f in fs),
            "victims": dict(collections.Counter(
                f"{f['victim']['gender']} {f['victim']['age_band']}" for f in fs).most_common(3)),
        })
    return months, out


def narrate(s: dict) -> str:
    """Template summary from the fact sheet. Expects s['clustered_firs']."""
    top, n = next(iter(s["mix"].items()))
    m = s["months"]
    txt = [f"{s['station']} registered {s['total']} FIRs between {_month_label(m[0])} and {_month_label(m[-1])}, "
           f"most often {top.replace('_', ' ')} ({n})."]
    txt.append(f"Reported losses total Rs {s['loss_inr']:,}.")
    if s["spikes"]:
        sp = s["spikes"][0]
        txt.append(f"{_month_label(sp['month'])} was a spike: {sp['count']} FIRs against a monthly baseline of {sp['baseline']}.")
    k = s.get("clustered_firs", 0)
    if k:
        txt.append(f"{k} FIR{'s' if k > 1 else ''} here {'are' if k > 1 else 'is'} linked to a cross-FIR cluster.")
    return " ".join(txt)
