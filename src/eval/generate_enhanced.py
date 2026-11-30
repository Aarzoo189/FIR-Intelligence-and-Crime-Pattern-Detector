"""eval/generate_enhanced.py — enhanced synthetic FIR set, stage 1: complex patterns and better decoys.

    python -m src.eval.generate_enhanced        # writes src/data/enhanced_v1/

The development set (200) and held-out set (124) stay untouched. This is a third,
separate set of 300 FIRs with its own answer key, built to stress the weak spots
the baseline showed (low automatic recall, wording the rules do not know).

Gang patterns (14 gangs, 88 FIRs)
  chain_mixed    A-B share a phone, B-C a UPI ID, C-D a named accused ... no single
                 identifier is common to the whole gang (indirect connections)
  partial        each FIR mentions at most one of a small pool of identifiers, so the
                 gang falls into fragments (partial connections)
  mule           one stable mule UPI ID in about 60% of FIRs, a fresh caller phone each time
  person_only    burglary / vehicle theft gangs connected only through named accused
  multicrime     one gang running two crime types, linked through shared identifiers
  vehicle        snatching gang: last four digits + vehicle description, a full plate in two FIRs
  split_geo      three districts, only two FIRs share an identifier
  longspan       ten months, three disconnected pairs
  overlap_pair   TWO different gangs with identical wording, same districts, overlapping dates

Decoys (29 unrelated FIRs labelled NONE; the `role` column says which kind)
  same_name      a gang member's name with a different father, same crime/district/dates/wording
  near_phone     a gang phone number with the last digit changed
  last4_diff     same last four digits as a gang vehicle, different vehicle
  last4_same     same last four digits AND same vehicle type, by coincidence
  hub_upi        one UPI ID reused across unrelated FIRs of three crime types
  mo_copy        gang wording copied exactly, same district and dates, no shared identifier

Plus 183 background FIRs. Wording: 7 more MO variants for the crime types and one
extra English and Hinglish narrative template per crime type.

Ground truth goes to enhanced_v1/answer_key/ in the same format as the other sets
(plus a `role` column the harness ignores). All data is fictional (Rule 6).
Stage 2 (data imperfections) will be applied on top of this set, so the labels stay the same.
This file lives in eval/ because it writes an answer key (Rule 1).
"""
import csv
import json
import re
from datetime import date, timedelta
from pathlib import Path

from src import settings
from src.eval import generate_heldout as H
from src.eval.generate_heldout import (ALIASES, CARS, CRIMES, LOCALITIES, MO_BANK, OCCUPATIONS, OFFICERS,
                                       PROPERTY, AMOUNTS, SECTIONS, TWO_WHEELERS, Gen)

SEED = 2027
START, END = date(2025, 1, 1), date(2026, 9, 30)
N_TOTAL = 300
OUT_NAME = "enhanced_v1"
CYBER = ("cyber_fraud_kyc", "fake_police_call", "job_scam")

MO_EXTRA = {
    "cyber_fraud_kyc": [
        {"who": "customer care executive", "pretext": "a wrongly credited amount had to be returned", "method": "approve a collect request on the payment app"},
        {"who": "electricity department officer", "pretext": "the power would be cut that night over an unpaid bill", "method": "install a remote access app"},
        {"who": "insurance verification agent", "pretext": "a policy bonus was ready to be released", "method": "share the card number and expiry date"},
    ],
    "fake_police_call": [
        {"who": "customs officer", "pretext": "a parcel with fake passports was addressed to the complainant", "method": "a Skype interrogation"},
        {"who": "CBI officer", "pretext": "the complainant's Aadhaar was linked to a money laundering case", "method": "online custody on a video call"},
    ],
    "job_scam": [
        {"what": "reviewing products for pay", "pretext": "a task unlock deposit"},
        {"what": "a part time hotel booking job", "pretext": "a membership activation fee"},
    ],
    "atm_card_swap": [
        {"method": "stood very close and pressed buttons saying the machine was slow"},
        {"method": "claimed the PIN pad was faulty and offered to enter the PIN"},
    ],
    "chain_snatching": [
        {"when": "6 in the evening", "method": "pretended to be lost and asked for an address"},
        {"when": "early morning", "method": "followed her from the temple gate"},
    ],
    "house_burglary": [
        {"method": "removed the window glass", "loot": "silver utensils and cash"},
        {"method": "forced the main gate lock", "loot": "a television and jewellery"},
    ],
    "vehicle_theft": [
        {"method": "CCTV showed a man starting it with a master key"},
        {"method": "the handle lock was found broken at the spot"},
    ],
}
MO_ALL = {c: MO_BANK[c] + MO_EXTRA[c] for c in CRIMES}


def narrative2(g, crime, lang, d, loc, mo, ids):
    """Extra templates so the set is not just the held-out wording again."""
    r = g.r
    ds = d.strftime("%d-%m-%Y")
    ph, upi = ids.get("phone_text"), ids.get("upi")
    amt = f"Rs {ids['amount']:,}"
    pay = f"to UPI ID {upi}" if upi else r.choice(["to a bank account given by the caller", "through a payment link"])
    pay_hi = f"UPI ID {upi} par" if upi else "ek bank account mein"
    caller = f"from mobile number {ph}" if ph else "from a private number"
    num_hi = f"number {ph}" if ph else "ek anjaan number"
    src = f"from {ph}" if ph else "from an unknown sender"
    veh = ids.get("vehicle_text")
    flee = f" The two then left on a {veh}." if veh else ""
    flee_hi = f" Dono {veh} par bhag gaye." if veh else ""

    if crime == "cyber_fraud_kyc":
        if lang == "en":
            return (f"On {ds} a call {caller} reached the complainant. The caller presented himself as the bank's {mo['who']} and said "
                    f"{mo['pretext']}. Following his instructions the complainant had to {mo['method']}, and {amt} was transferred {pay}.")
        return (f"Pratibedak ne bataya ki {ds} ko {num_hi} se call aaya. Caller bank ka {mo['who']} ban kar bola ki {mo['pretext']}. "
                f"Pratibedak ne {mo['method']} ke baad dekha ki {amt} {pay_hi} transfer ho chuke hain.")
    if crime == "fake_police_call":
        if lang == "en":
            return (f"A person {caller} claiming to be a {mo['who']} contacted the complainant on {ds}. He said {mo['pretext']} and put the "
                    f"complainant through {mo['method']}, warning against telling family. {amt} was then sent {pay}.")
        return (f"Dinank {ds} ko {num_hi} se {mo['who']} banke kisi ne phone kiya aur kaha ki {mo['pretext']}. "
                f"{mo['method']} ke dauran dar ke maare pratibedak ne {amt} {pay_hi} bhej diye.")
    if crime == "job_scam":
        if lang == "en":
            return (f"On {ds} a WhatsApp message {src} promised {mo['what']}. Later the sender demanded {mo['pretext']}; "
                    f"the complainant paid {amt} {pay} and was blocked soon after.")
        return (f"{ds} ko {num_hi} se {mo['what']} ke liye message aaya. Phir {mo['pretext']} maanga gaya aur {amt} {pay_hi} bhej diye, "
                f"uske baad number block kar diya gaya.")
    if crime == "atm_card_swap":
        if lang == "en":
            return (f"At an ATM near {loc} on {ds}, two men {mo['method']}. The complainant did not notice the card being swapped; "
                    f"{amt} was withdrawn soon after.{flee}")
        return f"{ds} ko {loc} ke ATM par do log aaye aur {mo['method']}. Card badal liya gaya aur baad mein {amt} nikal gaye.{flee_hi}"
    if crime == "chain_snatching":
        v = veh or "a motorcycle"
        if lang == "en":
            return (f"On {ds} at about {mo['when']}, two men on {v} reached the complainant near {loc}. They {mo['method']} "
                    f"and fled with a gold chain valued at {amt}.")
        return f"{ds} ko {mo['when']} {loc} ke paas {v} par do log aaye, {mo['method']} aur {amt} ki sone ki chain lekar nikal gaye."
    if crime == "house_burglary":
        if lang == "en":
            return (f"Returning home on {ds}, the complainant found the house near {loc} had been broken into. "
                    f"The thieves {mo['method']} and took {mo['loot']}, a loss of about {amt}.")
        return (f"{ds} ko ghar laut kar pratibedak ne dekha ki {loc} ke paas ghar mein chori ho gayi. "
                f"Chor {mo['method']} aur {mo['loot']} le gaye, nuksan lagbhag {amt}.")
    if crime == "vehicle_theft":
        plate, vn = ids.get("plate_text"), ids.get("vehicle_name")
        reg = f", registration {plate}," if plate else ""
        if lang == "en":
            return (f"The complainant's {vn}{reg} was parked near {loc} on {ds} and was found missing later; "
                    f"{mo['method']}. Worth about {amt}.")
        return f"{ds} ko {loc} ke paas khadi {vn}{reg} chori ho gayi; {mo['method']}. Keemat lagbhag {amt}."
    raise ValueError(crime)


class EGen(Gen):
    """Same primitives as the held-out generator, with unique FIR ids and member names, and no
    phone/UPI/plate shared with the development or held-out sets."""

    def __init__(self, seed=SEED):
        super().__init__(seed)
        self.used_names = set()
        data = settings.data_dir()
        for rel in ("firs.json", "heldout/firs.json"):
            text = (data / rel).read_text(encoding="utf-8")
            self.used_phones |= set(re.findall(r"\b[6-9]\d{9}\b", text))
            self.used_upis |= set(re.findall(r"[\w.]+@\w+", text))

    def fir_id(self, district, station, year):
        key = (district, station, year)
        self.serial[key] = self.serial.get(key, 0) + 1
        return f"{H.DCODE[district]}-{station[:3].upper()}-E{self.serial[key]:03d}-{year}"

    def member(self):
        while True:
            n, _ = self.name("M")
            if n not in self.used_names:
                self.used_names.add(n)
                return {"name": n, "father": self.name("M")[0], "alias": self.r.choice(ALIASES + [None, None])}

    def person(self, m, status="known"):
        return {"name": m["name"], "alias": m["alias"], "father_name": m["father"], "phone": None, "status": status}


def make_fir(g, gaz, crime, district, d, mo, ids, accused=None):
    r = g.r
    station = g.station(district, gaz)
    loc = r.choice(LOCALITIES[district])
    lang = "hinglish" if r.random() < 0.3 else "en"
    ids = dict(ids)
    ids["amount"] = g.amount(*AMOUNTS[crime])
    if crime == "vehicle_theft" and "vehicle_name" not in ids:
        ids["vehicle_name"] = r.choice(TWO_WHEELERS)[1]
    text = (narrative2 if r.random() < 0.5 else H.narrative)(g, crime, lang, d, loc, mo, ids)
    vname, gender = g.name()
    rep = d + timedelta(days=r.choice([0, 0, 1, 1, 2, 4]))
    prop = ids["vehicle_name"] if crime == "vehicle_theft" else r.choice(PROPERTY[crime])
    if accused is None:
        accused = [{"name": "Unknown", "alias": None, "father_name": None, "phone": None, "status": "unknown"}]
    elif isinstance(accused, dict):
        accused = [accused]
    return {
        "fir_id": g.fir_id(district, station, d.year), "district": district, "police_station": station,
        "date_reported": rep.isoformat(), "time_reported": f"{r.randrange(8, 22):02d}:{r.randrange(60):02d}",
        "date_occurred": d.isoformat(), "time_occurred": f"{r.randrange(24):02d}:{r.randrange(60):02d}",
        "sections": r.choice(SECTIONS[crime]),
        "complainant": {"name": vname, "father_or_husband_name": g.name("M")[0], "age": r.randrange(19, 78),
                        "gender": gender, "occupation": r.choice(OCCUPATIONS), "address": f"{loc}, {district}",
                        "phone": g.phone()},
        "accused": accused, "place_of_occurrence": f"{loc}, {district}",
        "property": {"type": prop, "value_inr": ids["amount"]},
        "language": lang, "narrative": text,
        "action_taken": "Case registered, investigation taken up", "investigating_officer": r.choice(OFFICERS),
    }


class Builder:
    def __init__(self, seed=SEED):
        self.g = EGen(seed)
        self.r = self.g.r
        raw = json.loads((settings.data_dir() / "gazetteer.json").read_text(encoding="utf-8"))
        self.gaz = {d["name"]: set(d["police_stations"]) for d in raw["districts"]}
        self.districts = sorted(self.gaz)
        self.firs, self.truth, self.gangs = [], [], []

    def emit(self, crime, district, d, mo, ids, accused=None, gid="NONE", role="background"):
        f = make_fir(self.g, self.gaz, crime, district, d, mo, ids, accused)
        self.firs.append(f)
        self.truth.append({"fir_id": f["fir_id"], "group_id": gid, "crime_type": crime, "role": role})
        return f

    def window(self, days):
        lo = self.g.day(START, END - timedelta(days=days))
        return lo, lo + timedelta(days=days)

    def new_gang(self, pattern, crime, n_districts=1, days=100, note=""):
        gid = f"E{len(self.gangs) + 1:02d}"
        gd = self.r.sample(self.districts, n_districts)
        profile = {"group_id": gid, "crime": crime, "pattern": pattern, "districts": sorted(gd), "members": [],
                   "phones": [], "upis": [], "slots": {}, "vehicle_last4": None, "window": [], "note": note}
        profile["window"] = [w.isoformat() for w in self.window(days)]
        self.gangs.append(profile)
        return profile

    # ---------------------------------------------------------------- gang patterns
    def _dates(self, p, n):
        lo, hi = (date.fromisoformat(x) for x in p["window"])
        return [self.g.day(lo, hi) for _ in range(n)]

    def chain_mixed(self, crimes, note):
        """FIR i and i+1 share a phone, a UPI ID or a named accused, cycling; nothing is shared by the whole gang."""
        crime = crimes[0]
        p = self.new_gang("chain_mixed" if len(set(crimes)) == 1 else "multicrime", "+".join(dict.fromkeys(crimes)),
                          n_districts=2, days=140, note=note)
        mo = {c: self.r.choice(MO_ALL[c]) for c in dict.fromkeys(crimes)}   # ordered: no set iteration
        p["slots"] = mo[crime] if len(mo) == 1 else mo
        members = [self.g.member() for _ in range(2)]
        p["members"] = [{"name": m["name"]} for m in members]
        n = len(crimes)
        slots = [{} for _ in range(n)]
        for i in range(n - 1):
            kind = ("phone", "upi", "person")[i % 3]
            if kind == "phone":
                v = self.g.phone(); p["phones"].append(v)
                slots[i]["phone"] = slots[i + 1]["phone"] = v
            elif kind == "upi":
                v = self.g.upi(0.2); p["upis"].append(v)
                slots[i]["upi"] = slots[i + 1]["upi"] = v
            else:
                m = self.r.choice(members)
                slots[i]["person"] = slots[i + 1]["person"] = m
        for i, d in enumerate(sorted(self._dates(p, n))):
            s = slots[i]
            ids = {"phone_text": self.g.fmt_phone(s["phone"] if "phone" in s else self.g.phone()),
                   "upi": s["upi"] if "upi" in s else (self.g.upi() if self.r.random() < 0.6 else None)}
            self.emit(crimes[i], self.r.choice(p["districts"]), d, mo[crimes[i]], ids,
                      self.g.person(s["person"]) if "person" in s else None, p["group_id"], "gang")
        used = {s["person"]["name"] for s in slots if "person" in s}
        p["members"] = [m for m in p["members"] if m["name"] in used]   # only members some FIR names

    def partial(self, crime, n, note):
        p = self.new_gang("partial", crime, n_districts=2, days=120, note=note)
        mo = self.r.choice(MO_ALL[crime]); p["slots"] = mo
        phones = [self.g.phone() for _ in range(3)]; upis = [self.g.upi() for _ in range(2)]
        p["phones"], p["upis"] = phones, upis
        for i, d in enumerate(sorted(self._dates(p, n))):
            roll = self.r.random()
            if i < 2:
                phone, upi = phones[0], None                      # at least one connected pair
            elif roll < 0.4:
                phone, upi = self.r.choice(phones), None
            elif roll < 0.65:
                phone, upi = None, self.r.choice(upis)
            else:
                phone, upi = None, None
            ids = {"phone_text": self.g.fmt_phone(phone or self.g.phone()),
                   "upi": upi or (self.g.upi() if self.r.random() < 0.5 else None)}
            self.emit(crime, self.r.choice(p["districts"]), d, mo, ids, None, p["group_id"], "gang")

    def mule(self, crime, n, note):
        p = self.new_gang("mule", crime, n_districts=2, days=110, note=note)
        mo = self.r.choice(MO_ALL[crime]); p["slots"] = mo
        mule = self.g.upi(0.3); p["upis"] = [mule]
        shared = set(self.r.sample(range(n), round(n * 0.6)))
        for i, d in enumerate(sorted(self._dates(p, n))):
            ids = {"phone_text": self.g.fmt_phone(self.g.phone()), "upi": mule if i in shared else self.g.upi()}
            self.emit(crime, self.r.choice(p["districts"]), d, mo, ids, None, p["group_id"], "gang")

    def person_only(self, crime, n, note):
        p = self.new_gang("person_only", crime, n_districts=2, days=130, note=note)
        mo = self.r.choice(MO_ALL[crime]); p["slots"] = mo
        a, b = self.g.member(), self.g.member()
        p["members"] = [{"name": a["name"]}, {"name": b["name"]}]
        who = [[a], [b], [a, b], [a], [b], [], [a], []][:n]       # FIR 3 names both: the only bridge
        for i, d in enumerate(sorted(self._dates(p, n))):
            district = self.r.choice(p["districts"])
            ids = {"plate_text": self.g.fmt_plate(self.g.plate(district))} if crime == "vehicle_theft" else {}
            acc = [self.g.person(m, self.r.choice(["known", "suspected"])) for m in who[i]] or None
            self.emit(crime, district, d, mo, ids, acc, p["group_id"], "gang")

    def vehicle(self, n, note):
        crime = "chain_snatching"
        p = self.new_gang("vehicle", crime, n_districts=2, days=110, note=note)
        mo = self.r.choice(MO_ALL[crime]); p["slots"] = mo
        desc, name = self.r.choice(TWO_WHEELERS); last4 = f"{self.r.randrange(1000, 9999)}"
        p["vehicle_last4"], p["vehicle"] = last4, f"{desc} {name}"
        rto, series, _ = self.g.plate(p["districts"][0])
        plate = self.g.fmt_plate((rto, series, last4))               # same bike, so same last four digits
        for i, d in enumerate(sorted(self._dates(p, n))):
            if i < 2:
                veh = f"{desc} {name} with registration number ending {last4}"   # anchors the rules can read
            elif i < 4:
                veh = f"{desc} {name} with {self.g.last4_phrase(last4)}"         # any phrasing
            elif i == 4:
                veh = f"{desc} {name}"                              # same bike, no digits: suggestion material
            else:
                veh = f"{desc} {name} bearing registration {plate}"              # two FIRs share the full plate
            self.emit(crime, self.r.choice(p["districts"]), d, mo, {"vehicle_text": veh}, None, p["group_id"], "gang")
        p["plate"] = plate

    def split_geo(self, n, note):
        crime = "atm_card_swap"
        p = self.new_gang("split_geo", crime, n_districts=3, days=140, note=note)
        mo = self.r.choice(MO_ALL[crime]); p["slots"] = mo
        desc, name = self.r.choice(CARS); last4 = f"{self.r.randrange(1000, 9999)}"
        p["vehicle_last4"] = last4
        for i, d in enumerate(sorted(self._dates(p, n))):
            if i < 2:
                veh = f"{desc} {name} with registration number ending {last4}"   # the two linked FIRs
            else:
                dd, nn = self.r.choice([c for c in CARS if c[1] != name])
                veh = f"{dd} {nn}" if self.r.random() < 0.6 else None
            self.emit(crime, p["districts"][i % 3], d, mo, {"vehicle_text": veh}, None, p["group_id"], "gang")

    def longspan(self, crime, n, note):
        p = self.new_gang("longspan", crime, n_districts=2, days=300, note=note)
        mo = self.r.choice(MO_ALL[crime]); p["slots"] = mo
        pairs = [("phone", self.g.phone()), ("upi", self.g.upi()), ("phone", self.g.phone())]
        p["phones"] = [v for k, v in pairs if k == "phone"]; p["upis"] = [v for k, v in pairs if k == "upi"]
        for i, d in enumerate(sorted(self._dates(p, n))):
            kind, v = pairs[i // 2]
            ids = {"phone_text": self.g.fmt_phone(v if kind == "phone" else self.g.phone()),
                   "upi": v if kind == "upi" else self.g.upi()}
            self.emit(crime, self.r.choice(p["districts"]), d, mo, ids, None, p["group_id"], "gang")

    def overlap_pair(self, crime, n, note):
        districts = self.r.sample(self.districts, 2)
        mo = self.r.choice(MO_ALL[crime])
        lo = self.g.day(START, END - timedelta(days=130))
        for k in range(2):
            p = self.new_gang("overlap_pair", crime, n_districts=2, days=100, note=note)
            p["districts"], p["slots"] = sorted(districts), mo
            p["window"] = [(lo + timedelta(days=15 * k)).isoformat(), (lo + timedelta(days=100 + 15 * k)).isoformat()]
            phone, upi = self.g.phone(), self.g.upi()
            p["phones"], p["upis"] = [phone], [upi]
            for i, d in enumerate(sorted(self._dates(p, n))):
                ids = {"phone_text": self.g.fmt_phone(phone if i <= 2 else self.g.phone()),
                       "upi": upi if i >= 2 else self.g.upi()}      # FIR 2 holds both: the bridge
                self.emit(crime, self.r.choice(districts), d, mo, ids, None, p["group_id"], "gang")

    # ---------------------------------------------------------------- decoys
    def _gang(self, pattern, nth=0):
        return [p for p in self.gangs if p["pattern"] == pattern][nth]

    def decoy_ids(self, crime, district):
        """Fresh, unshared identifiers, so a decoy shares only what it is meant to share."""
        if crime in CYBER:
            return {"phone_text": self.g.fmt_phone(self.g.phone()), "upi": self.g.upi() if self.r.random() < 0.6 else None}
        if crime == "vehicle_theft":
            return {"plate_text": self.g.fmt_plate(self.g.plate(district))}
        return {}

    def in_window(self, p):
        lo, hi = (date.fromisoformat(x) for x in p["window"])
        return self.g.day(lo, hi)

    def decoys(self):
        r, g = self.r, self.g
        # same name, different father, same crime / district / dates / wording
        named = [p for p in self.gangs if p["pattern"] in ("person_only", "chain_mixed", "multicrime") and p["members"]]
        for i in range(4):
            p = named[i % len(named)]
            m = p["members"][i % len(p["members"])]
            crime = p["crime"].split("+")[0]
            district = r.choice(p["districts"])
            mo = p["slots"] if "who" in p["slots"] or "method" in p["slots"] or "what" in p["slots"] else r.choice(MO_ALL[crime])
            acc = {"name": m["name"], "alias": None, "father_name": g.name("M")[0], "phone": None, "status": "suspected"}
            self.emit(crime, district, self.in_window(p), mo, self.decoy_ids(crime, district), acc, "NONE", "decoy_same_name")
        # a gang phone with its last digit changed
        for i in range(3):
            p = [x for x in self.gangs if x["phones"] and x["pattern"] not in ("overlap_pair",)][i]
            crime = p["crime"].split("+")[0]
            phone = p["phones"][0]
            near = phone[:-1] + str((int(phone[-1]) + 1 + i) % 10)
            while near in g.used_phones:
                near = near[:-1] + str((int(near[-1]) + 1) % 10)
            g.used_phones.add(near)
            ids = {"phone_text": g.fmt_phone(near), "upi": g.upi() if r.random() < 0.5 else None}
            self.emit(crime, r.choice(self.districts), g.day(), r.choice(MO_ALL[crime]), ids, None, "NONE", "decoy_near_phone")
        # same last four digits as the snatching gang: different bike, then same kind of bike
        v = self._gang("vehicle")
        crime = "chain_snatching"
        others = [t for t in TWO_WHEELERS if f"{t[0]} {t[1]}" != v["vehicle"]]
        for i in range(2):
            c, n = r.choice(others)
            self.emit(crime, r.choice(v["districts"]), self.in_window(v), r.choice(MO_ALL[crime]),
                      {"vehicle_text": f"{c} {n} with {g.last4_phrase(v['vehicle_last4'])}"}, None, "NONE", "decoy_last4_diff")
        for i in range(2):
            self.emit(crime, r.choice(self.districts), g.day(), r.choice(MO_ALL[crime]),
                      {"vehicle_text": f"{v['vehicle']} with {g.last4_phrase(v['vehicle_last4'])}"}, None, "NONE", "decoy_last4_same")
        # one UPI ID reused by unrelated FIRs of three crime types
        hub = g.upi(0.1)
        for i in range(6):
            crime = CYBER[i % 3]
            self.emit(crime, r.choice(self.districts), g.day(), r.choice(MO_ALL[crime]),
                      {"phone_text": g.fmt_phone(g.phone()), "upi": hub}, None, "NONE", "decoy_hub_upi")
        # gang wording copied exactly, same district and dates, nothing shared
        pool = [p for p in self.gangs if p["pattern"] not in ("multicrime", "overlap_pair")]
        for i in range(12):
            p = pool[i % len(pool)]
            crime = p["crime"]
            district = r.choice(p["districts"])
            ids = self.decoy_ids(crime, district)
            if crime in ("atm_card_swap", "chain_snatching"):
                dd, nn = r.choice(CARS if crime == "atm_card_swap" else TWO_WHEELERS)
                ids = {"vehicle_text": f"{dd} {nn}" if r.random() < 0.5 else None}
            self.emit(crime, district, self.in_window(p), p["slots"], ids, None, "NONE", "decoy_mo_copy")

    def background(self):
        r, g = self.r, self.g
        while len(self.firs) < N_TOTAL:
            crime = r.choice(CRIMES)
            district = r.choice(self.districts)
            ids = self.decoy_ids(crime, district)
            if crime in ("atm_card_swap", "chain_snatching") and r.random() < 0.5:
                dd, nn = r.choice(CARS if crime == "atm_card_swap" else TWO_WHEELERS)
                ids = {"vehicle_text": f"{dd} {nn} with {g.last4_phrase(f'{r.randrange(1000, 9999)}')}"}
            acc = None
            if r.random() < 0.1:
                m = g.member()
                acc = g.person(m, "suspected")
            self.emit(crime, district, g.day(), r.choice(MO_ALL[crime]), ids, acc, "NONE", "background")

    def build(self):
        self.chain_mixed(["cyber_fraud_kyc"] * 7, "indirect: phone, UPI, person, phone, UPI, person")
        self.chain_mixed(["job_scam"] * 6, "indirect chain across phone / UPI / person")
        self.partial("cyber_fraud_kyc", 7, "each FIR mentions at most one pooled identifier")
        self.partial("fake_police_call", 6, "each FIR mentions at most one pooled identifier")
        self.mule("job_scam", 8, "one mule UPI ID in about 60% of FIRs, fresh phones")
        self.mule("cyber_fraud_kyc", 6, "one mule UPI ID in about 60% of FIRs, fresh phones")
        self.person_only("house_burglary", 6, "named accused only, one FIR names both members")
        self.person_only("vehicle_theft", 5, "named accused only, one FIR names both members")
        self.chain_mixed(["fake_police_call"] * 4 + ["cyber_fraud_kyc"] * 4, "one gang, two crime types")
        self.vehicle(7, "last four digits + vehicle in 4 FIRs, vehicle only in 1, full plate in 2")
        self.split_geo(6, "three districts; only two FIRs share last four digits and vehicle")
        self.longspan("job_scam", 6, "ten months; three disconnected pairs of the same gang")
        self.overlap_pair("job_scam", 5, "two different gangs, identical wording, same districts, overlapping dates")
        self.decoys()
        self.background()
        order = list(range(len(self.firs)))
        self.r.shuffle(order)
        return [self.firs[i] for i in order], [self.truth[i] for i in order], self.gangs


def generate(seed=SEED):
    return Builder(seed).build()


def write(out_dir: Path | None = None, seed=SEED) -> Path:
    out = Path(out_dir or settings.data_dir() / OUT_NAME)
    from src.eval.freeze import guard_write
    guard_write(out)
    (out / "answer_key").mkdir(parents=True, exist_ok=True)
    firs, truth, gangs = generate(seed)
    (out / "firs.json").write_text(json.dumps(firs, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(out / "answer_key" / "ground_truth.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ["fir_id", "group_id", "crime_type", "role"])
        w.writeheader()
        w.writerows(truth)
    (out / "answer_key" / "gang_profiles.json").write_text(json.dumps(gangs, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    p = write()
    firs = json.loads((p / "firs.json").read_text(encoding="utf-8"))
    gt = list(csv.DictReader(open(p / "answer_key" / "ground_truth.csv", encoding="utf-8")))
    gang_firs = sum(1 for t in gt if t["group_id"] != "NONE")
    roles = {}
    for t in gt:
        roles[t["role"]] = roles.get(t["role"], 0) + 1
    print(f"wrote {len(firs)} FIRs to {p} ({gang_firs} in 14 gangs, {len(firs) - gang_firs} unrelated)")
    print(roles)
