"""ingest/rule_extract.py — rule-based identifier extraction (baseline, and the source of truth for identifiers).

Every identifier comes with a character span so the dashboard can highlight
it and the validator can prove it is really in the narrative.
"""
import re

from src.ingest.normalize import canon_phone

PHONE_RX = re.compile(r"(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}")
UPI_SUFFIXES = ["ybl", "oksbi", "okaxis", "okhdfcbank", "okicici", "paytm", "upi", "apl", "ibl", "axl"]
UPI_RX = re.compile(r"\b[\w.]+@(?:" + "|".join(UPI_SUFFIXES) + r")\b", re.IGNORECASE)
VREG_RX = re.compile(r"\bUP[\s-]?\d{1,2}[\s-]?[A-Z]{1,3}[\s-]?\d{4}\b", re.IGNORECASE)
VLAST_RX = re.compile(r"ending\s+(\d{4})\b", re.IGNORECASE)
AMT_RX = re.compile(r"Rs\.?\s?([\d,]+)")

_COLORS = r"\b(white|black|grey|gray|red|blue|silver|green|yellow)\b"
VDESC_RX = re.compile(
    _COLORS
    + r"\s+((?:swift dzire|dzire|pulsar|splendor|activa|alto|wagonr|bolero|scorpio|apache)"
    r"(?:\s(?:car|motorcycle|bike))?|scooty|scooter|motorcycle|bike|car)\b",
    re.IGNORECASE,
)


def canon_vreg(s: str) -> str:
    return re.sub(r"[\s-]", "", s).upper()


def rule_extract(f: dict) -> dict:
    """Extract hard identifiers and amounts from a normalised FIR dict."""
    text = f["narrative"]
    phones, upis, vregs, vlast, evidence = [], [], [], [], []

    for m in PHONE_RX.finditer(text):
        p = canon_phone(m.group(0))
        if p and p != f["victim"]["phone"]:
            phones.append(p)
            evidence.append({"kind": "phone", "value": p, "start": m.start(), "end": m.end()})

    for m in UPI_RX.finditer(text):
        u = m.group(0).lower()
        upis.append(u)
        evidence.append({"kind": "upi", "value": u, "start": m.start(), "end": m.end()})

    for m in VREG_RX.finditer(text):
        v = canon_vreg(m.group(0))
        vregs.append(v)
        evidence.append({"kind": "vehicle_reg", "value": v, "start": m.start(), "end": m.end()})

    for m in VLAST_RX.finditer(text):
        vlast.append(m.group(1))
        evidence.append({"kind": "vehicle_last4", "value": m.group(1), "start": m.start(), "end": m.end()})

    vdesc = None
    m = VDESC_RX.search(text)
    if m:
        vdesc = re.sub(r"\s+", " ", m.group(0)).lower()
        evidence.append({"kind": "vehicle_desc", "value": vdesc, "start": m.start(), "end": m.end()})

    # Phones from the structured accused field (not in narrative, so no span)
    for a in f["accused"]:
        if a["phone"] and a["phone"] not in phones:
            phones.append(a["phone"])

    amounts = [int(a.replace(",", "")) for a in AMT_RX.findall(text) if a.replace(",", "").isdigit()]

    return {
        "phones": sorted(set(phones)),
        "upis": sorted(set(upis)),
        "vehicle_regs": sorted(set(vregs)),
        "vehicle_last4": sorted(set(vlast)),
        "vehicle_desc": vdesc,
        "amounts": amounts,
        "evidence": evidence,
    }
