"""eval/generate_unseen.py — independent test: crime patterns no earlier set contains.

    python -m src.eval.generate_unseen        # writes src/data/unseen_v1/

200 FIRs with new schemes, new wording and new ways of connecting a gang. Crime
types stay those of the taxonomy; what is new is how the crimes are done and how
the FIRs of one gang are related.

Gang patterns (8 gangs)
  phone_handover   each FIR names two numbers; the second reappears in the next FIR
  bank_account     one bank account number and IFSC, fresh phones
  call_handle      one video-call ID, fresh phones and UPI IDs
  alias_only       accused unnamed, only a nickname recorded
  escalation       one gang moving across three crime types, linked pair by pair
  name_forms       one accused written in full, with initials, or without the middle name
  marked_man       no identifier at all, only the same physical description
  record_phone     the phone appears only in the accused field, never in the narrative

Decoys (labelled NONE; `role` column)
  official_number  one genuine helpline quoted by unrelated complainants
  recycled_number  one number in two unrelated FIRs more than a year apart
  merchant_upi     one shop's UPI ID mentioned by unrelated complainants
  common_alias     the gang's nickname used for someone else
  namesake         a gang member's full name with a different father

Protocol: written without running the tool on it, scored once, and not changed
after seeing the scores (tests pin the committed files to this generator). The
author knows how the tool works, so "unseen" means unseen by the tool's rules and
models, not a blind test by a third party. All data is fictional (Rule 6).
This file lives in eval/ because it writes an answer key (Rule 1).
"""
import csv
import json
import re
from datetime import date, timedelta
from pathlib import Path

from src import settings
from src.eval.generate_enhanced import EGen
from src.eval.generate_heldout import (AMOUNTS, DCODE, LOCALITIES, OCCUPATIONS, OFFICERS, PROPERTY, SECTIONS,
                                       TWO_WHEELERS)

SEED = 2029
START, END = date(2025, 1, 1), date(2026, 9, 30)
N_TOTAL = 200
OUT_NAME = "unseen_v1"
MIDDLE = ["Pratap", "Kumar", "Nath", "Prakash"]

# scheme -> (crime type, English template, Hinglish template). {x} = the sentence carrying identifiers.
SCHEMES = {
    "qr_sale": ("cyber_fraud_kyc",
                "The complainant had listed an old sofa for sale online. On {ds} a buyer sent a QR code saying that scanning it would credit the price; instead {amt} left the account. {x}",
                "Pratibedak ne purana saman online bechne ke liye dala tha. {ds} ko kharidar ne QR code bheja aur scan karte hi {amt} khate se kat gaye. {x}"),
    "sim_block": ("cyber_fraud_kyc",
                  "On {ds} the complainant was told the SIM card would stop working by night unless an SMS code was forwarded. After forwarding it, net banking was taken over and {amt} was moved out. {x}",
                  "{ds} ko bataya gaya ki SIM raat tak band ho jayega, SMS code forward karne par net banking hack ho gayi aur {amt} nikal gaye. {x}"),
    "narcotics_arrest": ("fake_police_call",
                         "On {ds} the complainant was informed that a courier in the complainant's name held banned drugs. A man in uniform on video declared a digital arrest and forced a transfer of {amt} for verification. {x}",
                         "{ds} ko kaha gaya ki aapke naam ke courier mein drugs mile hain. Vardi wale aadmi ne video par digital arrest bata kar {amt} verification ke naam par mangwaye. {x}"),
    "movie_tasks": ("job_scam",
                    "The complainant was added to a Telegram group on {ds} that paid for rating films. Small payouts came first, then prepaid tasks, and {amt} was never returned. {x}",
                    "{ds} ko Telegram group mein film rating ka kaam diya gaya. Pehle thoda paisa mila, phir prepaid task ke naam par {amt} le liye. {x}"),
    "skimmer": ("atm_card_swap",
                "The complainant used a cash machine near {loc} on {ds}; a device had been fitted over the card slot and a bystander watched the PIN being typed. {amt} was later withdrawn elsewhere. {x}",
                "{ds} ko {loc} ke ATM ke card slot par machine lagi thi aur paas khade aadmi ne PIN dekh liya; baad mein {amt} nikal gaye. {x}"),
    "survey_grab": ("chain_snatching",
                    "On {ds} near {loc} a woman holding a survey form stopped the complainant, and while the complainant was reading it her companion pulled off a gold chain worth {amt}. {x}",
                    "{ds} ko {loc} ke paas survey form wali mahila ne roka aur uske saathi ne {amt} ki sone ki chain kheench li. {x}"),
    "meter_visit": ("house_burglary",
                    "On {ds} two persons claiming to check the gas meter visited the house near {loc}; the same afternoon, with the family out, the almirah was emptied of valuables worth {amt}. {x}",
                    "{ds} ko gas meter check karne ke bahane do log {loc} wale ghar aaye; dopahar mein ghar khali hone par almirah se {amt} ka saman chala gaya. {x}"),
    "parking_key": ("vehicle_theft",
                    "The complainant left the {vehicle} at a paid parking lot near {loc} on {ds} and handed the key to the attendant; by evening both the attendant and the vehicle, worth {amt}, were gone. {x}",
                    "{ds} ko {loc} ki parking mein {vehicle} aur chabi attendant ko di thi; shaam tak attendant aur {amt} ki gaadi dono gayab the. {x}"),
}


class Builder:
    def __init__(self, seed=SEED):
        self.g = EGen(seed)
        self.r = self.g.r
        data = settings.data_dir()
        text = (data / "enhanced_v1" / "firs.json").read_text(encoding="utf-8")
        self.g.used_phones |= set(re.findall(r"\b[6-9]\d{9}\b", text))
        self.g.used_upis |= set(re.findall(r"[\w.]+@\w+", text))
        raw = json.loads((data / "gazetteer.json").read_text(encoding="utf-8"))
        self.gaz = {d["name"]: set(d["police_stations"]) for d in raw["districts"]}
        self.districts = sorted(self.gaz)
        self.firs, self.truth, self.gangs = [], [], []

    # ---------------------------------------------------------------- primitives
    def emit(self, scheme, district, d, extra="", accused=None, gid="NONE", role="background"):
        r, g = self.r, self.g
        crime, en, hi = SCHEMES[scheme]
        station = g.station(district, self.gaz)
        loc = r.choice(LOCALITIES[district])
        lang = "hinglish" if r.random() < 0.35 else "en"
        amount = g.amount(*AMOUNTS[crime])
        colour, model = r.choice(TWO_WHEELERS)
        text = (hi if lang == "hinglish" else en).format(
            ds=d.strftime("%d-%m-%Y"), loc=loc, amt=f"Rs {amount:,}", vehicle=f"{colour} {model}", x=extra).strip()
        vname, gender = g.name()
        n = len(self.firs) + 1
        fir_id = f"U-{n:03d}-{d.year}"                 # replaced after shuffling, so ids carry no order
        f = {
            "fir_id": fir_id, "district": district, "police_station": station,
            "date_reported": (d + timedelta(days=r.choice([0, 0, 1, 2, 3]))).isoformat(),
            "time_reported": f"{r.randrange(8, 22):02d}:{r.randrange(60):02d}",
            "date_occurred": d.isoformat(), "time_occurred": f"{r.randrange(24):02d}:{r.randrange(60):02d}",
            "sections": r.choice(SECTIONS[crime]),
            "complainant": {"name": vname, "father_or_husband_name": g.name("M")[0], "age": r.randrange(19, 78),
                            "gender": gender, "occupation": r.choice(OCCUPATIONS), "address": f"{loc}, {district}",
                            "phone": g.phone()},
            "accused": accused or [{"name": "Unknown", "alias": None, "father_name": None, "phone": None,
                                    "status": "unknown"}],
            "place_of_occurrence": f"{loc}, {district}",
            "property": {"type": f"{colour} {model}" if crime == "vehicle_theft" else r.choice(PROPERTY[crime]),
                         "value_inr": amount},
            "language": lang, "narrative": text,
            "action_taken": "Case registered, investigation taken up", "investigating_officer": r.choice(OFFICERS),
        }
        self.firs.append(f)
        self.truth.append({"fir_id": fir_id, "group_id": gid, "crime_type": crime, "role": role})
        return f

    def gang(self, pattern, crime, n_districts=2):
        p = {"group_id": f"U{len(self.gangs) + 1:02d}", "crime": crime, "pattern": pattern,
             "districts": sorted(self.r.sample(self.districts, n_districts)), "members": [], "phones": [], "upis": [],
             "slots": {}, "vehicle_last4": None, "window": []}
        lo = self.g.day(START, END - timedelta(days=120))
        p["window"] = [lo.isoformat(), (lo + timedelta(days=120)).isoformat()]
        self.gangs.append(p)
        return p

    def dates(self, p, n):
        lo, hi = (date.fromisoformat(x) for x in p["window"])
        return sorted(self.g.day(lo, hi) for _ in range(n))

    def put(self, p, scheme, d, extra="", accused=None):
        return self.emit(scheme, self.r.choice(p["districts"]), d, extra, accused, p["group_id"], "gang")

    def ph(self, number):
        return self.g.fmt_phone(number)

    def unknown(self, alias):
        return [{"name": "Unknown", "alias": alias, "father_name": None, "phone": None, "status": "suspected"}]

    def named(self, name, father, phone=None):
        return [{"name": name, "alias": None, "father_name": father, "phone": phone, "status": "suspected"}]

    # ---------------------------------------------------------------- gangs
    def build_gangs(self):
        r, g = self.r, self.g

        p = self.gang("phone_handover", "cyber_fraud_kyc")
        phones = [g.phone() for _ in range(8)]
        p["phones"] = phones[1:-1]
        for i, d in enumerate(self.dates(p, 7)):
            self.put(p, "qr_sale", d, f"The call came from {self.ph(phones[i])} and the caller asked to be rung back on {self.ph(phones[i + 1])}.")

        p = self.gang("bank_account", "job_scam")
        account, ifsc = f"{r.randrange(10 ** 11, 10 ** 12)}", f"FAKE0{r.randrange(100000, 999999)}"
        p["slots"] = {"account": account, "ifsc": ifsc}
        for d in self.dates(p, 6):
            self.put(p, "movie_tasks", d, f"Money was deposited in account number {account}, IFSC {ifsc}, after contact from {self.ph(g.phone())}.")

        p = self.gang("call_handle", "fake_police_call", 3)
        handle = f"live:ncb.desk.{r.randrange(100, 999)}"
        p["slots"] = {"handle": handle}
        for d in self.dates(p, 6):
            self.put(p, "narcotics_arrest", d, f"The video call ID was {handle}; payment went to UPI ID {g.upi()}.")

        p = self.gang("alias_only", "house_burglary")
        alias = "Teda"
        p["slots"] = {"alias": alias}
        for d in self.dates(p, 5):
            self.put(p, "meter_visit", d, f"A neighbour heard one visitor call the other {alias}.", self.unknown(alias))

        p = self.gang("escalation", "job_scam+cyber_fraud_kyc+fake_police_call")
        upi, phone = g.upi(0), g.phone()
        p["upis"], p["phones"] = [upi], [phone]
        ds = self.dates(p, 9)
        for d in ds[:3]:
            self.put(p, "movie_tasks", d, f"Deposits were made to UPI ID {upi}.")
        for i, d in enumerate(ds[3:6]):
            self.put(p, "sim_block", d, f"The caller used {self.ph(phone)}" + (f" and the money reached UPI ID {upi}." if i < 2 else "."))
        for d in ds[6:]:
            self.put(p, "narcotics_arrest", d, f"The first call was from {self.ph(phone)}.")

        p = self.gang("name_forms", "vehicle_theft")
        m = g.member()
        first, last = m["name"].split()[0], m["name"].split()[-1]
        middle = r.choice(MIDDLE)
        forms = [f"{first} {middle} {last}", f"{first[0]}. {middle[0]}. {last}", f"{first} {last}",
                 f"{first} {middle} {last}", f"{first[0]}.{middle[0]}. {last}"]
        p["members"] = [{"name": forms[0]}]
        for form, d in zip(forms, self.dates(p, 5)):
            self.put(p, "parking_key", d, f"The attendant had given the name {form}.", self.named(form, m["father"]))
        self.namesake = (forms[0], m["father"])

        p = self.gang("marked_man", "atm_card_swap")
        mark = "a burn mark across the left hand"
        p["slots"] = {"mark": mark}
        for d in self.dates(p, 6):
            self.put(p, "skimmer", d, f"The bystander had {mark} and wore a green cap.")

        p = self.gang("record_phone", "chain_snatching")
        number = g.phone()
        p["phones"] = [number]
        m = g.member()
        for i, d in enumerate(self.dates(p, 6)):
            acc = self.unknown(None)
            acc[0]["phone"] = number if i < 4 else None
            self.put(p, "survey_grab", d, "A pamphlet with a contact number was left behind.", acc)

    # ---------------------------------------------------------------- decoys and background
    def build_decoys(self):
        r, g = self.r, self.g
        helpline = g.phone()
        for scheme in ("qr_sale", "sim_block", "movie_tasks", "narcotics_arrest", "sim_block", "qr_sale"):
            self.emit(scheme, r.choice(self.districts), g.day(START, END),
                      f"Later the complainant rang the bank helpline {self.ph(helpline)} to block the account.", None,
                      "NONE", "decoy_official_number")
        for scheme in ("sim_block", "movie_tasks"):
            number = g.phone()
            for lo, hi in ((START, date(2025, 3, 31)), (date(2026, 7, 1), END)):
                self.emit(scheme, r.choice(self.districts), g.day(lo, hi), f"The caller used {self.ph(number)}.", None,
                          "NONE", "decoy_recycled_number")
        shop = "rechargehub@paytm"
        for scheme in ("qr_sale", "sim_block", "movie_tasks", "qr_sale"):
            self.emit(scheme, r.choice(self.districts), g.day(START, END),
                      f"That morning the complainant had recharged a phone through UPI ID {shop}; the fraudster's number was {self.ph(g.phone())}.",
                      None, "NONE", "decoy_merchant_upi")
        for _ in range(3):
            self.emit("meter_visit", r.choice(self.districts), g.day(START, END), "A shopkeeper mentioned a man called Teda.",
                      self.unknown("Teda"), "NONE", "decoy_common_alias")
        name, father = self.namesake
        for _ in range(3):
            other = father
            while other == father:
                other = g.name("M")[0]
            self.emit("parking_key", r.choice(self.districts), g.day(START, END),
                      f"The attendant had given the name {name}.", self.named(name, other), "NONE", "decoy_namesake")

    def build_background(self):
        r, g = self.r, self.g
        while len(self.firs) < N_TOTAL:
            scheme = r.choice(sorted(SCHEMES))
            crime = SCHEMES[scheme][0]
            extra = ""
            if crime in ("cyber_fraud_kyc", "fake_police_call", "job_scam"):
                extra = f"The contact number was {self.ph(g.phone())} and the UPI ID was {g.upi()}."
            self.emit(scheme, r.choice(self.districts), g.day(START, END), extra)

    def build(self):
        self.build_gangs()
        self.build_decoys()
        self.build_background()
        order = list(range(len(self.firs)))
        self.r.shuffle(order)
        firs, truth = [self.firs[i] for i in order], [self.truth[i] for i in order]
        serial: dict = {}
        for f, t in zip(firs, truth):
            code = DCODE[f["district"]] + "-" + f["police_station"][:3].upper()
            serial[code] = serial.get(code, 0) + 1
            f["fir_id"] = t["fir_id"] = f"{code}-U{serial[code]:03d}-{f['date_occurred'][:4]}"
        return firs, truth, self.gangs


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
    gt = list(csv.DictReader(open(p / "answer_key" / "ground_truth.csv", encoding="utf-8")))
    roles: dict[str, int] = {}
    for t in gt:
        roles[t["role"]] = roles.get(t["role"], 0) + 1
    print(f"wrote {len(gt)} FIRs to {p}")
    print(roles)
