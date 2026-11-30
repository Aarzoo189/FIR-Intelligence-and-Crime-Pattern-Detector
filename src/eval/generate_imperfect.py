"""eval/generate_imperfect.py — enhanced synthetic FIR set, stage 2: data imperfections.

    python -m src.eval.generate_imperfect      # writes src/data/enhanced_v1_imperfect/

Takes the stage 1 set (enhanced_v1) and damages it the way real records are damaged.
The FIR ids, labels and gang profiles are copied unchanged, so any change in score
against enhanced_v1 is caused by the imperfections alone.

    missing fields          time of occurrence, complainant age / occupation / father /
                            phone, loss value, accused father's name
    spelling variations     accused names ("Rakesh" -> "Raakesh"), words in the narrative
    inconsistent identifiers phone, UPI, plate and "ending 1234" written in other styles;
                            a few phone numbers partly masked

What was done to each FIR is logged in answer_key/imperfections.csv.
All data is fictional (Rule 6). This file lives in eval/ because it writes an answer key (Rule 1).
"""
import copy
import csv
import json
import random
import re
import shutil
from pathlib import Path

from src import settings

SEED = 2028
SOURCE_NAME = "enhanced_v1"
OUT_NAME = "enhanced_v1_imperfect"

# probability that each imperfection hits a field or occurrence it applies to
RATES = {
    "missing_time": 0.15, "missing_age": 0.12, "missing_occupation": 0.12, "missing_complainant_father": 0.15,
    "missing_complainant_phone": 0.10, "missing_value": 0.15, "missing_accused_father": 0.30,
    "name_spelling": 0.30, "word_spelling": 0.04,
    "phone_style": 0.30, "phone_masked": 0.05, "upi_style": 0.25, "plate_style": 0.30, "ending_style": 0.30,
}

PHONE = re.compile(r"(?<![\w.])(?:\+91[- ]?)?[6-9]\d{2}[ ]?\d{2}[ ]?\d[ ]?\d{4}(?!\w)")
UPI = re.compile(r"\b[\w.]+@\w+")
PLATE = re.compile(r"\b(?:U\.P\. ?|UP[- ]?)\d{2}[- ]?[A-Z]{2}[- ]?\d{4}\b")
ENDING = re.compile(r"\bending(?: in)? (\d{4})\b")

# (pattern, replacement): common ways one Indian name is transliterated
NAME_SWAPS = [("sh", "s"), ("ee", "i"), ("a", "aa"), ("i", "ee"), ("v", "w"), ("u", "oo"), ("th", "t"), ("ya", "iya")]


def spell_word(r: random.Random, word: str) -> str:
    """One typing slip: drop, double or swap a letter. The first letter is kept."""
    if len(word) < 5:
        return word
    i = r.randrange(1, len(word) - 1)
    kind = r.choice(("drop", "double", "swap"))
    if kind == "drop":
        return word[:i] + word[i + 1:]
    if kind == "double":
        return word[:i] + word[i] + word[i:]
    return word[:i] + word[i + 1] + word[i] + word[i + 2:]


def spell_name(r: random.Random, name: str) -> str:
    parts = name.split()
    k = r.randrange(len(parts))
    w = parts[k]
    options = [(a, b) for a, b in NAME_SWAPS if a in w[1:]]
    if options:
        a, b = r.choice(options)
        parts[k] = w[0] + w[1:].replace(a, b, 1)
    else:
        parts[k] = spell_word(r, w)
    return " ".join(parts)


def restyle_phone(r: random.Random, text: str) -> str:
    d = re.sub(r"\D", "", text)[-10:]
    return r.choice([f"0{d}", f"{d[:5]}-{d[5:]}", f"{d[:3]}-{d[3:6]}-{d[6:]}", f"+91.{d[:5]}.{d[5:]}", f"91{d}"])


def mask_phone(r: random.Random, text: str) -> str:
    d = re.sub(r"\D", "", text)[-10:]
    return r.choice([f"{d[:5]}XXXXX", f"XXXXXX{d[6:]}"])


def restyle_upi(r: random.Random, text: str) -> str:
    user, _, bank = text.partition("@")
    return r.choice([text.upper(), f"{user} @{bank}", f"{user}@ {bank}", f"{user}(at){bank}"])


def restyle_plate(r: random.Random, text: str) -> str:
    raw = re.sub(r"[^A-Z0-9]", "", text)            # UP80ZT5825
    a, b, c, d = raw[:2], raw[2:4], raw[4:6], raw[6:]
    return r.choice([f"{a} {b}{c} {d}", f"{raw.lower()}", f"{a}-{b} {c}-{d}", f"{a} {b} {c}{d}", f"{a}/{b}/{c}/{d}"])


def restyle_ending(r: random.Random, digits: str) -> str:
    return r.choice([f"ending with {digits}", f"ending no. {digits}", f"last digits {digits}", f"ke aakhri ank {digits}"])


def damage_narrative(r: random.Random, text: str, log: list) -> str:
    """Rewrite identifiers first, then misspell ordinary words, never touching an identifier."""
    kept: list[str] = []

    def hold(value: str) -> str:
        kept.append(value)
        return f"\x00{len(kept) - 1}\x00"

    def identifier(pattern, kind, restyle):
        def sub(m):
            if r.random() < RATES[kind]:
                log.append(kind)
                return hold(restyle(m))
            return hold(m.group(0))
        return lambda t: pattern.sub(sub, t)

    text = identifier(UPI, "upi_style", lambda m: restyle_upi(r, m.group(0)))(text)
    text = identifier(PLATE, "plate_style", lambda m: restyle_plate(r, m.group(0)))(text)
    text = identifier(ENDING, "ending_style", lambda m: restyle_ending(r, m.group(1)))(text)

    def phone(m):
        roll = r.random()
        if roll < RATES["phone_masked"]:
            log.append("phone_masked")
            return hold(mask_phone(r, m.group(0)))
        if roll < RATES["phone_masked"] + RATES["phone_style"]:
            log.append("phone_style")
            return hold(restyle_phone(r, m.group(0)))
        return hold(m.group(0))
    text = PHONE.sub(phone, text)

    def word(m):
        if r.random() < RATES["word_spelling"]:
            new = spell_word(r, m.group(0))
            if new != m.group(0):
                log.append("word_spelling")
            return new
        return m.group(0)
    text = re.sub(r"\b[A-Za-z]{5,}\b", word, text)
    return re.sub("\x00(\\d+)\x00", lambda m: kept[int(m.group(1))], text)


def damage(r: random.Random, fir: dict) -> tuple[dict, list]:
    f, log = copy.deepcopy(fir), []

    def drop(obj, key, kind):
        if obj.get(key) is not None and r.random() < RATES[kind]:
            obj[key] = None
            log.append(kind)

    drop(f, "time_occurred", "missing_time")
    c = f["complainant"]
    drop(c, "age", "missing_age")
    drop(c, "occupation", "missing_occupation")
    drop(c, "father_or_husband_name", "missing_complainant_father")
    drop(c, "phone", "missing_complainant_phone")
    drop(f["property"], "value_inr", "missing_value")
    for a in f["accused"]:
        if a["status"] == "unknown":
            continue
        drop(a, "father_name", "missing_accused_father")
        if r.random() < RATES["name_spelling"]:
            a["name"] = spell_name(r, a["name"])
            log.append("name_spelling")
    f["narrative"] = damage_narrative(r, f["narrative"], log)
    return f, log


def generate(source: list, seed: int = SEED) -> tuple[list, list]:
    """Return (damaged FIRs, imperfection log rows), in the source order."""
    r = random.Random(seed)
    firs, rows = [], []
    for fir in source:
        f, log = damage(r, fir)
        firs.append(f)
        rows += [{"fir_id": f["fir_id"], "imperfection": k, "count": log.count(k)} for k in sorted(set(log))]
    return firs, rows


def write(out_dir: Path | None = None, seed: int = SEED, source_dir: Path | None = None) -> Path:
    src = Path(source_dir or settings.data_dir() / SOURCE_NAME)
    out = Path(out_dir or settings.data_dir() / OUT_NAME)
    from src.eval.freeze import guard_write
    guard_write(out)
    (out / "answer_key").mkdir(parents=True, exist_ok=True)
    firs, rows = generate(json.loads((src / "firs.json").read_text(encoding="utf-8")), seed)
    (out / "firs.json").write_text(json.dumps(firs, ensure_ascii=False, indent=2), encoding="utf-8")
    for name in ("ground_truth.csv", "gang_profiles.json"):
        shutil.copyfile(src / "answer_key" / name, out / "answer_key" / name)
    with open(out / "answer_key" / "imperfections.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ["fir_id", "imperfection", "count"])
        w.writeheader()
        w.writerows(rows)
    return out


if __name__ == "__main__":
    p = write()
    rows = list(csv.DictReader(open(p / "answer_key" / "imperfections.csv", encoding="utf-8")))
    totals: dict[str, int] = {}
    for row in rows:
        totals[row["imperfection"]] = totals.get(row["imperfection"], 0) + int(row["count"])
    print(f"wrote {p} ({len({x['fir_id'] for x in rows})} FIRs changed)")
    print(totals)
