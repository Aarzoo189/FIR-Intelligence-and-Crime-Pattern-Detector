"""ingest/normalize.py — canonical normalisation of a raw FIR dict.

Exports
-------
UNKNOWN_NAMES       Placeholders that mean "identity unknown" (Rule 2).
is_unknown_name(n)  True when *n* is one of those placeholders.
canon_phone(s)      Normalise a phone string to a 10-digit Indian mobile, or None.
age_band(a)         Map an integer age to a display band string.
normalize_fir(raw)  Raw FIR record -> canonical in-memory shape.

Rule 2 (unknown accused -> None) is enforced here, and only known names are
kept in the accused list, so nothing downstream can link on "Unknown".
"""
import re
from datetime import datetime

UNKNOWN_NAMES = {"unknown", "unknown person", "अज्ञात", "n/a", "na", "not known", "none", ""}


def is_unknown_name(name: str | None) -> bool:
    return (name or "").strip().lower() in UNKNOWN_NAMES


def canon_phone(s: str | None) -> str | None:
    """Return a 10-digit Indian mobile number, or None if *s* is not one."""
    if not s:
        return None
    d = re.sub(r"\D", "", str(s))
    if len(d) > 10 and d.startswith("91"):
        d = d[2:]
    if len(d) == 11 and d.startswith("0"):
        d = d[1:]
    return d if re.fullmatch(r"[6-9]\d{9}", d) else None


def age_band(a: int | None) -> str:
    if a is None:
        return "unknown"
    for lo, hi in [(0, 17), (18, 29), (30, 44), (45, 59)]:
        if a <= hi:
            return f"{lo}-{hi}"
    return "60+"


def normalize_person(a: dict) -> dict | None:
    """Normalise one accused entry. Unknown persons keep their entry with name=None (Rule 2)."""
    status = a.get("status", "unknown")
    name = a.get("name")
    if status == "unknown" or is_unknown_name(name):
        name = None
    return {
        "name": name.strip() if name else None,
        "alias": a.get("alias") or None,
        "father": a.get("father_name") or a.get("father") or None,
        "phone": canon_phone(a.get("phone")),
        "status": status,
        "source": a.get("source", "fir_record"),
    }


def normalize_fir(raw: dict) -> dict:
    occ = datetime.fromisoformat(f"{raw['date_occurred']}T{raw.get('time_occurred') or '00:00'}")
    rep = datetime.fromisoformat(f"{raw['date_reported']}T{raw.get('time_reported') or '00:00'}")

    accused = [p for p in (normalize_person(a) for a in raw.get("accused") or []) if p]

    c = raw["complainant"]
    return {
        "id": raw["fir_id"],
        "district": raw["district"],
        "station": raw["police_station"],
        "occurred": occ.isoformat(),
        "reported": rep.isoformat(),
        "delay_h": round((rep - occ).total_seconds() / 3600, 1),
        "date_conflict": rep < occ,
        "sections": raw["sections"],
        "language": raw.get("language"),
        "place": raw.get("place_of_occurrence"),
        "victim": {
            "name": c.get("name"),
            "age": c.get("age"),
            "age_band": age_band(c.get("age")),
            "gender": c.get("gender"),
            "occupation": c.get("occupation"),
            "area": c.get("address"),
            "phone": canon_phone(c.get("phone")),
        },
        # Every accused entry, including unknown ones (name=None). Linking only
        # ever uses entries whose name is not None.
        "accused": accused,
        "property": raw["property"],
        "narrative": raw["narrative"],
    }
