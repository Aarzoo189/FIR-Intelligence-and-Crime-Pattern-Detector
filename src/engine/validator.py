"""engine/validator.py — the gate every extraction passes before the store.

check(raw_fir, payload, source) -> (ok, reasons)

Returns *all* failures so the LLM can fix everything in one resubmission.

What is checked
---------------
Shape        required keys, types, crime_type_conf in [0, 1]
Taxonomy     crime_type is a taxonomy id; MO slots are allowed for that type
Rule 2       no person named "Unknown"/"अज्ञात"/"N/A"/... ; role in the enum
Rule 4       every MO slot and person carries a quote found word-for-word in
             the narrative (skipped for the rule baseline, which has no quotes);
             a person's quote must mention that person
Grounding    every phone, UPI ID, vehicle plate and plate fragment must really
             occur in the narrative (or, for phones, in the FIR's structured
             accused field). A made-up identifier would create a 0.9 link, so
             this applies to every source, the rule baseline included.
Hygiene      phone format, helpline stoplist, victim's own phone excluded,
             UPI lowercase + known suffix, vehicle reg uppercase, no spaces
"""
import functools
import json
import re
import unicodedata

from src import settings
from src.ingest.normalize import canon_phone, is_unknown_name
from src.ingest.rule_extract import UPI_SUFFIXES

REQUIRED_KEYS = {"crime_type", "crime_type_conf", "mo_slots", "identifiers", "people"}
ROLES = {"accused", "victim", "witness"}
MIN_QUOTE_LEN = 3

_PHONE_RE = re.compile(r"^[6-9]\d{9}$")
_UPI_RE = re.compile(r"^[a-z0-9._-]+@(" + "|".join(UPI_SUFFIXES) + r")$")
_VREG_RE = re.compile(r"^[A-Z]{2}\d{1,2}[A-Z]{1,3}\d{4}$")


@functools.lru_cache(maxsize=4)
def reference(data_dir: str | None = None) -> dict:
    d = settings.data_dir() if data_dir is None else data_dir
    from pathlib import Path
    d = Path(d)
    tax = json.loads((d / "taxonomy.json").read_text(encoding="utf-8"))
    mo = json.loads((d / "mo_schema.json").read_text(encoding="utf-8"))
    stop = json.loads((d / "stoplist.json").read_text(encoding="utf-8"))
    return {
        "crime_types": {c["id"] for c in tax["crime_types"]},
        "slots": {ct: {s["slot"] for s in slots} for ct, slots in mo["slots_by_crime_type"].items()},
        "stoplist": {e["number"] for e in stop["stoplist"]},
        "taxonomy": tax,
        "mo_schema": mo,
    }


def norm(text: str) -> str:
    """NFC-normalise, collapse whitespace, casefold (for quote matching)."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip().casefold()


def quote_present(quote: str, narrative: str) -> bool:
    return norm(quote) in norm(narrative)


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _phone_in_narrative(phone: str, narrative: str) -> bool:
    # Every phone-like run in the narrative, canonicalised, compared exactly
    for m in re.finditer(r"\+?[\d][\d\s-]{8,16}\d", narrative):
        if canon_phone(m.group(0)) == phone:
            return True
    return False


def check(raw_fir: dict | None, payload: dict, source: str = "llm") -> tuple[bool, list[str]]:
    if raw_fir is None:
        return False, ["FIR not found in store"]
    if not isinstance(payload, dict):
        return False, ["payload must be a JSON object"]

    ref = reference()
    narrative = raw_fir["narrative"]
    skip_quotes = source == "rule_baseline"
    reasons: list[str] = []

    missing = REQUIRED_KEYS - payload.keys()
    if missing:
        reasons.append(f"missing required keys: {sorted(missing)}")

    # crime type
    ct = payload.get("crime_type")
    if "crime_type" in payload and ct not in ref["crime_types"]:
        reasons.append(f"unknown crime_type {ct!r} (allowed: {sorted(ref['crime_types'])})")
    conf = payload.get("crime_type_conf")
    if "crime_type_conf" in payload and (not isinstance(conf, (int, float)) or isinstance(conf, bool) or not 0 <= conf <= 1):
        reasons.append(f"crime_type_conf must be a number between 0 and 1, got {conf!r}")

    # MO slots
    slots = payload.get("mo_slots", {})
    if not isinstance(slots, dict):
        reasons.append("mo_slots must be an object")
        slots = {}
    allowed = ref["slots"].get(ct, set())
    for name, val in slots.items():
        if ct in ref["crime_types"] and name not in allowed:
            reasons.append(f"slot {name!r} is not allowed for crime_type {ct!r} (allowed: {sorted(allowed)})")
        if not isinstance(val, dict) or "value" not in val:
            reasons.append(f"slot {name!r} must be an object with 'value' and 'quote'")
            continue
        if not skip_quotes:
            q = val.get("quote")
            if not isinstance(q, str) or len(q.strip()) < MIN_QUOTE_LEN:
                reasons.append(f"slot {name!r} is missing a quote (Rule 4)")
            elif not quote_present(q, narrative):
                reasons.append(f"slot {name!r} quote not found in narrative: «{q[:80]}»")

    # identifiers
    ids = payload.get("identifiers", {})
    if not isinstance(ids, dict):
        reasons.append("identifiers must be an object")
        ids = {}
    victim_phone = canon_phone((raw_fir.get("complainant") or {}).get("phone"))
    field_phones = {canon_phone(a.get("phone")) for a in raw_fir.get("accused") or []} - {None}
    upper_compact = re.sub(r"[\s-]", "", narrative).upper()
    lower_narr = narrative.lower()

    for k in ("phones", "upis", "vehicle_regs", "vehicle_last4"):
        if not isinstance(ids.get(k, []), list):
            reasons.append(f"identifiers.{k} must be an array")
            ids = {**ids, k: []}

    for p in ids.get("phones", []):
        if not isinstance(p, str) or not _PHONE_RE.fullmatch(p):
            reasons.append(f"phone {p!r} is not a canonical 10-digit Indian mobile (starts 6-9, no +91/0/spaces)")
        elif p in ref["stoplist"]:
            reasons.append(f"phone {p!r} is a helpline number (stoplist)")
        elif p == victim_phone:
            reasons.append(f"phone {p!r} is the complainant's own number, not an accused identifier")
        elif not (_phone_in_narrative(p, narrative) or p in field_phones):
            reasons.append(f"phone {p!r} does not appear in the narrative or the accused field")

    for u in ids.get("upis", []):
        if not isinstance(u, str):
            reasons.append(f"UPI ID {u!r} must be a string")
        elif u != u.lower():
            reasons.append(f"UPI ID {u!r} must be lowercase")
        elif not _UPI_RE.fullmatch(u):
            reasons.append(f"UPI ID {u!r} does not match <handle>@<{'|'.join(UPI_SUFFIXES)}>")
        elif not re.search(r"(?<![\w.])" + re.escape(u) + r"\b", lower_narr):
            reasons.append(f"UPI ID {u!r} does not appear in the narrative")

    for v in ids.get("vehicle_regs", []):
        if not isinstance(v, str) or " " in v or v != v.upper():
            reasons.append(f"vehicle_reg {v!r} must be uppercase with no spaces (e.g. UP80CD2690)")
        elif not _VREG_RE.fullmatch(v):
            reasons.append(f"vehicle_reg {v!r} is not a valid registration format")
        elif v not in upper_compact:
            reasons.append(f"vehicle_reg {v!r} does not appear in the narrative")

    for v in ids.get("vehicle_last4", []):
        if not isinstance(v, str) or not re.fullmatch(r"\d{4}", v):
            reasons.append(f"vehicle_last4 {v!r} must be exactly 4 digits")
        elif not re.search(r"(?<!\d)" + v + r"(?!\d)", narrative):
            reasons.append(f"vehicle_last4 {v!r} does not appear in the narrative")

    vd = ids.get("vehicle_desc")
    if vd is not None and not isinstance(vd, str):
        reasons.append("identifiers.vehicle_desc must be a string or null")

    # people
    people = payload.get("people", [])
    if not isinstance(people, list):
        reasons.append("people must be an array")
        people = []
    for i, p in enumerate(people):
        if not isinstance(p, dict):
            reasons.append(f"people[{i}] must be an object")
            continue
        name = p.get("name")
        if not isinstance(name, str) or is_unknown_name(name):
            reasons.append(f"people[{i}] has an unknown-person name {name!r}; leave unknown people out (Rule 2)")
            continue
        if p.get("role") not in ROLES:
            reasons.append(f"people[{i}] ({name}) role must be one of {sorted(ROLES)}")
        if not skip_quotes:
            q = p.get("quote")
            if not isinstance(q, str) or len(q.strip()) < MIN_QUOTE_LEN:
                reasons.append(f"people[{i}] ({name}) is missing a quote (Rule 4)")
            elif not quote_present(q, narrative):
                reasons.append(f"people[{i}] ({name}) quote not found in narrative: «{q[:80]}»")
            elif not any(tok.casefold() in norm(q) for tok in name.split() if len(tok) > 1):
                reasons.append(f"people[{i}] quote does not mention {name!r}")

    return not reasons, reasons
