"""eval/generate_heldout.py — a held-out FIR test set the rules were never tuned on.

    python -m src.eval.generate_heldout          # writes src/data/heldout/

The development set (src/data/firs.json) has one wording template per crime
type, and the rule extractor and classifier were written with it in view.
This generator produces a separate set with a fixed seed so the result is
reproducible, and deliberately varies what real FIRs vary:

  wording       several phrasings per crime type, English and Hinglish
  phones        "9000012345", "90000 12345", "+91-9000012345", "900 001 2345"
  UPI IDs       common handles plus bank handles (@axisbank, @hdfcbank, @sbi)
  plates        "UP32 AB 1234", "UP-32-AB-1234", "U.P. 32 AB 1234"
  fragments     "ending 1234", "ending in 1234", "last four digits 1234"
  vehicles      models outside the rule lists (Royal Enfield, TVS Jupiter, ...)
  sections      some FIRs filed under different but plausible sections
  hub number    one spoofed number reused across unrelated FIRs of 3 crime types
  decoys        unrelated FIRs that copy a gang's wording exactly

Ground truth is written next to it in answer_key/, in the same format as the
development answer key. All names, numbers and IDs are fictional (Rule 6).
This file lives in eval/ because it writes an answer key (Rule 1).
"""
import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

from src import settings

SEED = 2026
START, END = date(2025, 7, 1), date(2026, 6, 30)

DCODE = {"Agra": "AGR", "Ghaziabad": "GZB", "Kanpur Nagar": "KNP", "Lucknow": "LKO", "Varanasi": "VNS"}
LOCALITIES = {
    "Agra": ["Kamla Nagar", "Dayal Bagh", "Shahganj", "Belanganj", "Lohamandi"],
    "Ghaziabad": ["Raj Nagar", "Vaishali", "Kaushambi", "Crossings Republik", "Govindpuram"],
    "Kanpur Nagar": ["Govind Nagar", "Kidwai Nagar", "Shastri Nagar", "Panki", "Arya Nagar"],
    "Lucknow": ["Aliganj", "Indira Nagar", "Aminabad", "Mahanagar", "Jankipuram"],
    "Varanasi": ["Sigra", "Lanka", "Bhelupur", "Sarnath", "Pandeypur"],
}
FIRST_M = ["Rakesh", "Sunil", "Manoj", "Vikas", "Ajay", "Pankaj", "Deepak", "Sanjeev", "Arvind", "Rohit",
           "Naresh", "Mukesh", "Alok", "Vinod", "Imran", "Salim", "Gaurav", "Kamal", "Harish", "Yogesh"]
FIRST_F = ["Sunita", "Rekha", "Poonam", "Anita", "Kavita", "Shalini", "Meena", "Neha", "Seema", "Farzana",
           "Pooja", "Rashmi", "Usha", "Geeta", "Nazia", "Priya", "Lata", "Asha", "Ritu", "Sarita"]
LAST = ["Sharma", "Verma", "Gupta", "Yadav", "Singh", "Mishra", "Tiwari", "Srivastava", "Pandey", "Chauhan",
        "Khan", "Ansari", "Rawat", "Saxena", "Agarwal", "Shukla", "Dubey", "Maurya", "Kushwaha", "Nigam"]
ALIASES = ["Chhotu", "Pappu", "Bablu", "Golu", "Monu", "Lallan", "Kallu", "Raju"]
OCCUPATIONS = ["Teacher", "Shopkeeper", "Nurse", "Retired government employee", "Housewife", "Clerk",
               "Student", "Driver", "Businessman", "Private job", "Farmer", "Accountant", "Pharmacist"]
OFFICERS = ["SI A. K. Tiwari", "SI M. L. Verma", "SI P. S. Chauhan", "SI R. K. Dubey", "SI N. K. Maurya"]
UPI_KNOWN = ["ybl", "oksbi", "okaxis", "paytm", "ibl", "upi", "okicici"]
UPI_BANK = ["axisbank", "hdfcbank", "sbi", "kotak"]   # real-world handles the rule regex does not know
HANDLES = ["pay", "help", "care", "refund", "verify", "secure", "support", "desk", "kyc", "service", "jobs", "earn"]
TWO_WHEELERS = [("black", "Royal Enfield motorcycle"), ("red", "Hero Glamour"), ("blue", "TVS Jupiter scooter"),
                ("black", "Bajaj Pulsar"), ("grey", "Honda Activa"), ("white", "TVS Apache")]
CARS = [("white", "Maruti Ertiga car"), ("silver", "Hyundai i10 car"), ("white", "Swift Dzire car"), ("grey", "Maruti Alto car")]
RTO = {"Agra": "80", "Ghaziabad": "14", "Kanpur Nagar": "78", "Lucknow": "32", "Varanasi": "65"}

CRIMES = ["cyber_fraud_kyc", "fake_police_call", "job_scam", "atm_card_swap", "chain_snatching",
          "house_burglary", "vehicle_theft"]


class Gen:
    def __init__(self, seed=SEED):
        self.r = random.Random(seed)
        self.used_phones, self.used_upis, self.used_plates = set(), set(), set()
        self.serial = {}

    # ---------------------------------------------------------------- primitives
    def name(self, gender=None):
        g = gender or self.r.choice("MF")
        return f"{self.r.choice(FIRST_M if g == 'M' else FIRST_F)} {self.r.choice(LAST)}", g

    def phone(self):
        while True:
            p = self.r.choice(["90000", "80000", "70000", "60000", "98765", "91234"]) + f"{self.r.randrange(100000):05d}"
            if p not in self.used_phones:
                self.used_phones.add(p)
                return p

    def fmt_phone(self, p):
        style = self.r.choices(["plain", "split", "plus", "plusdash", "three"], [30, 25, 20, 10, 15])[0]
        return {"plain": p, "split": f"{p[:5]} {p[5:]}", "plus": f"+91 {p}", "plusdash": f"+91-{p}",
                "three": f"{p[:3]} {p[3:6]} {p[6:]}"}[style]

    def upi(self, bank_share=0.2):
        while True:
            suffix = self.r.choice(UPI_BANK) if self.r.random() < bank_share else self.r.choice(UPI_KNOWN)
            sep = self.r.choice([".", "", "_"])
            u = f"{self.r.choice(HANDLES)}{sep}{self.r.randrange(10, 99)}@{suffix}"
            if u not in self.used_upis:
                self.used_upis.add(u)
                return u

    def plate(self, district):
        while True:
            p = (RTO[district], "".join(self.r.choice("ABCDEFGHJKLMNPRSTUVWXYZ") for _ in range(2)), f"{self.r.randrange(1000, 9999)}")
            if p not in self.used_plates:
                self.used_plates.add(p)
                return p

    def fmt_plate(self, p):
        rto, series, num = p
        style = self.r.choices(["spaced", "dash", "compact", "dotted"], [45, 20, 20, 15])[0]
        return {"spaced": f"UP{rto} {series} {num}", "dash": f"UP-{rto}-{series}-{num}",
                "compact": f"UP{rto}{series}{num}", "dotted": f"U.P. {rto} {series} {num}"}[style]

    def last4_phrase(self, last4):
        return self.r.choice([f"registration number ending {last4}", f"number plate ending in {last4}",
                              f"a number plate with last four digits {last4}"])

    def day(self, lo=START, hi=END):
        return lo + timedelta(days=self.r.randrange((hi - lo).days + 1))

    def amount(self, lo, hi):
        return self.r.randrange(lo // 500, hi // 500) * 500

    def station(self, district, gaz):
        return self.r.choice(sorted(gaz[district]))

    def fir_id(self, district, station, year):
        key = (district, station, year)
        self.serial[key] = self.serial.get(key, 0) + 1
        return f"{DCODE[district]}-{station[:3].upper()}-H{self.serial[key]:03d}-{year}"


# ---------------------------------------------------------------- narratives

def narrative(g: Gen, crime, lang, d, loc, mo, ids):
    """Build one narrative. mo = gang-specific wording (or a random one), ids = identifiers to mention."""
    r = g.r
    ds = d.strftime("%d-%m-%Y")
    ph = ids.get("phone_text")
    upi = ids.get("upi")
    amt = f"Rs {ids['amount']:,}"
    pay = f"to UPI ID {upi}" if upi else r.choice(["to a bank account given by the caller", "through a payment link"])
    pay_hi = f"UPI ID {upi} par" if upi else "ek bank account mein"

    if crime == "cyber_fraud_kyc":
        caller = f"from mobile number {ph}" if ph else "from a private number"
        if lang == "en":
            return r.choice([
                f"On {ds} the complainant got a call {caller}. The caller claimed to be from the bank's {mo['who']} and said {mo['pretext']}. "
                f"He asked the complainant to {mo['method']}. Soon after, {amt} was debited and sent {pay}.",
                f"The complainant reported that on {ds} a person called {caller}, introduced himself as {mo['who']} of the bank "
                f"and warned that {mo['pretext']}. On his instructions the complainant agreed to {mo['method']}, after which {amt} went {pay}.",
            ])
        return (f"Dinank {ds} ko pratibedak ke paas {('mobile number ' + ph) if ph else 'ek private number'} se phone aaya. "
                f"Caller ne khud ko bank ka {mo['who']} bataya aur kaha ki {mo['pretext']}. Usne bola {mo['method']}. "
                f"Iske baad khate se {amt} {pay_hi} chale gaye.")

    if crime == "fake_police_call":
        caller = f"from {ph}" if ph else "from an unknown number"
        if lang == "en":
            return r.choice([
                f"On {ds} the complainant received a video call {caller}. The caller wore a uniform, said he was a {mo['who']} and told the complainant "
                f"that {mo['pretext']}. He said the complainant was under {mo['method']} and must not tell anyone. Out of fear the complainant paid {amt} {pay}.",
                f"The complainant states that a man calling {caller} on {ds} posed as a {mo['who']} and claimed {mo['pretext']}. "
                f"He kept the complainant on {mo['method']} for hours and demanded money to close the matter. The complainant sent {amt} {pay}.",
            ])
        return (f"Dinank {ds} ko {('number ' + ph) if ph else 'ek anjaan number'} se video call aaya. Call karne wale ne khud ko {mo['who']} bataya "
                f"aur kaha ki {mo['pretext']}. Usne pratibedak ko {mo['method']} mein rakha aur dara kar {amt} {pay_hi} jama karwa liye.")

    if crime == "job_scam":
        src = f"from {ph}" if ph else "from an unknown sender"
        if lang == "en":
            return r.choice([
                f"On {ds} the complainant received a WhatsApp message {src} offering {mo['what']}. After a few small payouts the "
                f"complainant was added to a Telegram group and told to pay {mo['pretext']}. The complainant paid {amt} {pay} and the group was deleted.",
                f"The complainant was contacted {src} on {ds} with an offer of {mo['what']}. The organisers asked for {mo['pretext']} "
                f"before releasing earnings. {amt} was paid {pay}, after which all contact stopped.",
            ])
        return (f"Dinank {ds} ko pratibedak ko {('number ' + ph) if ph else 'ek anjaan number'} se WhatsApp par {mo['what']} ka offer aaya. "
                f"Baad mein {mo['pretext']} ke naam par {amt} {pay_hi} bhejwa liye gaye aur number band ho gaya.")

    if crime == "atm_card_swap":
        veh = ids.get("vehicle_text")
        flee = f" The two then left on a {veh}." if veh else ""
        flee_hi = f" Dono {veh} par bhag gaye." if veh else ""
        if lang == "en":
            return r.choice([
                f"On {ds} the complainant was withdrawing money at the ATM near {loc} when two young men {mo['method']}. "
                f"While helping, one of them exchanged the complainant's card. Later {amt} was withdrawn from the account.{flee}",
                f"The complainant went to an ATM near {loc} on {ds}. Two persons {mo['method']} and in the confusion replaced the card "
                f"with another one. Messages later showed withdrawals of {amt}.{flee}",
            ])
        return (f"Pratibedak dinank {ds} ko {loc} ke ATM par gaye the. Do ladke {mo['method']} aur madad ke bahane card badal diya. "
                f"Baad mein khate se {amt} nikal liye gaye.{flee_hi}")

    if crime == "chain_snatching":
        veh = ids.get("vehicle_text") or "a motorcycle"
        if lang == "en":
            return r.choice([
                f"On {ds} at about {mo['when']} the complainant was walking near {loc} when two men on {veh} came from behind, "
                f"{mo['method']} and pulled the gold chain from the complainant's neck. The chain was worth about {amt}.",
                f"The complainant reported that on {ds} near {loc}, riders on {veh} {mo['method']} and snatched a gold chain worth {amt} before speeding away.",
            ])
        return (f"Dinank {ds} ko {mo['when']} pratibedak {loc} ke paas paidal ja rahe the. {veh} par sawar do log aaye, "
                f"{mo['method']} aur gale se sone ki chain kheench kar bhag gaye. Chain ki keemat lagbhag {amt} thi.")

    if crime == "house_burglary":
        if lang == "en":
            return r.choice([
                f"The complainant's family had gone to a wedding and the house near {loc} was locked. On returning on {ds} they found "
                f"that the thieves had {mo['method']} and taken {mo['loot']} worth about {amt}.",
                f"On the night of {ds} the house of the complainant near {loc} was empty. Unknown persons {mo['method']} "
                f"and stole {mo['loot']}. The total loss is about {amt}.",
            ])
        return (f"Pratibedak ka parivar bahar gaya tha aur {loc} wala ghar band tha. Dinank {ds} ko pata chala ki chor {mo['method']} "
                f"aur {mo['loot']} chura le gaye, keemat lagbhag {amt}.")

    if crime == "vehicle_theft":
        plate = ids.get("plate_text")
        veh = ids.get("vehicle_name")
        reg = f", registration {plate}," if plate else ""
        if lang == "en":
            return r.choice([
                f"The complainant parked a {veh}{reg} outside a shop near {loc} on {ds}. Within half an hour it was missing; "
                f"{mo['method']}. The vehicle is worth about {amt}.",
                f"On {ds} the complainant's {veh}{reg} was stolen from near {loc}. Neighbours said {mo['method']}. Value about {amt}.",
            ])
        return (f"Dinank {ds} ko pratibedak ne apni {veh}{reg} {loc} ke paas khadi ki thi. Thodi der baad gaadi gayab thi; "
                f"{mo['method']}. Keemat lagbhag {amt}.")
    raise ValueError(crime)


MO_BANK = {
    "cyber_fraud_kyc": [
        {"who": "verification officer", "pretext": "the account would be frozen that evening", "method": "download a screen sharing app called QuickSupport"},
        {"who": "credit card cell", "pretext": "a large reward balance would lapse", "method": "read out the one time password"},
        {"who": "PAN update desk", "pretext": "the PAN was not linked and the account was blocked", "method": "open a link and enter the card details"},
    ],
    "fake_police_call": [
        {"who": "Mumbai crime branch inspector", "pretext": "a courier with drugs had been booked in the complainant's name", "method": "digital arrest on video"},
        {"who": "narcotics bureau officer", "pretext": "the complainant's SIM was used in a smuggling case", "method": "a continuous video call"},
        {"who": "cyber cell officer", "pretext": "obscene content had been uploaded from the complainant's number", "method": "house arrest over video"},
    ],
    "job_scam": [
        {"what": "work rating hotels online for commission", "pretext": "a VIP upgrade fee"},
        {"what": "a data entry job from home", "pretext": "a refundable registration charge"},
        {"what": "liking videos for daily income", "pretext": "a tax clearance amount"},
    ],
    "atm_card_swap": [
        {"method": "pretended that the machine was stuck and offered help"},
        {"method": "told the complainant that the cash had not come out"},
    ],
    "chain_snatching": [
        {"when": "7 in the morning", "method": "asked the way to the hospital"},
        {"when": "8 in the evening", "method": "slowed down beside the complainant"},
    ],
    "house_burglary": [
        {"method": "cut the window grill", "loot": "cash and gold ornaments"},
        {"method": "broke open the back door", "loot": "jewellery, a laptop and cash"},
    ],
    "vehicle_theft": [
        {"method": "two youths were seen pushing it away"},
        {"method": "someone opened the lock with a duplicate key"},
    ],
}

SECTIONS = {
    "cyber_fraud_kyc": [["BNS 318(4)", "BNS 319(2)", "IT Act 66D"], ["BNS 318(4)", "IT Act 66C"]],
    "fake_police_call": [["BNS 308(2)", "BNS 319(2)", "IT Act 66D"], ["BNS 318(4)", "BNS 319(2)", "IT Act 66D"]],
    "job_scam": [["BNS 318(4)", "BNS 319(2)", "IT Act 66D"], ["BNS 318(4)", "IT Act 66D"]],
    "atm_card_swap": [["BNS 318(4)", "BNS 303(2)"], ["BNS 303(2)", "BNS 319(2)"]],
    "chain_snatching": [["BNS 304(2)", "BNS 3(5)"], ["BNS 304(2)"]],
    "house_burglary": [["BNS 331(4)", "BNS 305(a)"], ["BNS 331(3)", "BNS 305(a)"]],
    "vehicle_theft": [["BNS 303(2)"], ["BNS 303(2)", "BNS 317(2)"]],
}
PROPERTY = {
    "cyber_fraud_kyc": ["cash (online transfer)"], "fake_police_call": ["cash (online transfer)"],
    "job_scam": ["cash (online transfer)"], "atm_card_swap": ["cash (ATM withdrawal)", "cash withdrawn from account"],
    "chain_snatching": ["gold chain", "gold mangalsutra"],
    "house_burglary": ["cash, jewellery and a laptop", "gold ornaments and cash"],
}
AMOUNTS = {"cyber_fraud_kyc": (8000, 250000), "fake_police_call": (50000, 900000), "job_scam": (5000, 150000),
           "atm_card_swap": (10000, 90000), "chain_snatching": (40000, 180000), "house_burglary": (30000, 400000),
           "vehicle_theft": (40000, 220000)}


def make_fir(g: Gen, gaz, crime, district, d, mo, ids, accused=None):
    r = g.r
    station = g.station(district, gaz)
    loc = r.choice(LOCALITIES[district])
    lang = "hinglish" if r.random() < 0.3 else "en"
    ids = dict(ids)
    ids["amount"] = g.amount(*AMOUNTS[crime])
    if crime == "vehicle_theft" and "vehicle_name" not in ids:
        ids["vehicle_name"] = r.choice(TWO_WHEELERS)[1]
    text = narrative(g, crime, lang, d, loc, mo, ids)
    vname, gender = g.name()
    rep = d + timedelta(days=r.choice([0, 0, 1, 1, 2, 4]))
    prop = ids["vehicle_name"] if crime == "vehicle_theft" else r.choice(PROPERTY[crime])
    acc = accused or {"name": "Unknown", "alias": None, "father_name": None, "phone": None, "status": "unknown"}
    return {
        "fir_id": g.fir_id(district, station, d.year), "district": district, "police_station": station,
        "date_reported": rep.isoformat(), "time_reported": f"{r.randrange(8, 22):02d}:{r.randrange(60):02d}",
        "date_occurred": d.isoformat(), "time_occurred": f"{r.randrange(24):02d}:{r.randrange(60):02d}",
        "sections": r.choice(SECTIONS[crime]),
        "complainant": {"name": vname, "father_or_husband_name": g.name("M")[0], "age": r.randrange(19, 78),
                        "gender": gender, "occupation": r.choice(OCCUPATIONS), "address": f"{loc}, {district}",
                        "phone": g.phone()},
        "accused": [acc], "place_of_occurrence": f"{loc}, {district}",
        "property": {"type": prop, "value_inr": ids["amount"]},
        "language": lang, "narrative": text,
        "action_taken": "Case registered, investigation taken up", "investigating_officer": r.choice(OFFICERS),
    }


def generate(seed=SEED):
    g = Gen(seed)
    r = g.r
    gaz_raw = json.loads((settings.data_dir() / "gazetteer.json").read_text(encoding="utf-8"))
    gaz = {d["name"]: set(d["police_stations"]) for d in gaz_raw["districts"]}
    districts = sorted(gaz)
    firs, truth, gangs = [], [], []

    # ------------------------------------------------ 8 gangs
    gang_crimes = ["cyber_fraud_kyc", "fake_police_call", "job_scam", "atm_card_swap",
                   "chain_snatching", "house_burglary", "vehicle_theft", "cyber_fraud_kyc"]
    for gi, crime in enumerate(gang_crimes, 1):
        gid = f"H{gi:02d}"
        size = r.randrange(4, 9)
        gd = r.sample(districts, r.choice([1, 2, 2]))
        lo = g.day(START, END - timedelta(days=120))
        window = (lo, lo + timedelta(days=r.randrange(60, 150)))
        mo = r.choice(MO_BANK[crime])
        members = []
        for _ in range(r.choice([1, 2])):
            n, _g = g.name("M")
            members.append({"name": n, "father": g.name("M")[0], "alias": r.choice(ALIASES + [None, None])})
        phones = [g.phone() for _ in range(r.choice([1, 2]))]
        upis = [g.upi(0.25) for _ in range(r.choice([1, 2]))]
        veh_desc, veh_name = r.choice(CARS if crime == "atm_card_swap" else TWO_WHEELERS)
        last4 = f"{r.randrange(1000, 9999)}"
        uses_vehicle = crime in ("atm_card_swap", "chain_snatching")
        profile = {"group_id": gid, "crime": crime, "districts": sorted(gd), "members": members,
                   "phones": phones if crime in ("cyber_fraud_kyc", "fake_police_call", "job_scam") else [],
                   "upis": upis if crime in ("cyber_fraud_kyc", "fake_police_call", "job_scam") else [],
                   "slots": mo, "vehicle_last4": last4 if uses_vehicle else None,
                   "window": [window[0].isoformat(), window[1].isoformat()]}
        gangs.append(profile)

        for k in range(size):
            d = g.day(*window)
            district = r.choice(gd)
            ids, accused = {}, None
            # what links this FIR to its gang: ~35% share nothing hard (MO wording only)
            signal = r.choices(["hard", "person", "none"], [50, 15, 35])[0]
            if crime in ("cyber_fraud_kyc", "fake_police_call", "job_scam"):
                ids["phone_text"] = g.fmt_phone(r.choice(phones)) if signal == "hard" or r.random() < 0.3 and signal != "none" else g.fmt_phone(g.phone())
                ids["upi"] = r.choice(upis) if signal == "hard" and r.random() < 0.7 else (g.upi() if r.random() < 0.7 else None)
            elif uses_vehicle:
                if signal == "hard":
                    ids["vehicle_text"] = f"{veh_desc} {veh_name} with {g.last4_phrase(last4)}"
                else:
                    ids["vehicle_text"] = f"{r.choice(TWO_WHEELERS)[0]} {r.choice(TWO_WHEELERS)[1]}" if crime == "chain_snatching" else None
            elif crime == "vehicle_theft":
                ids["vehicle_name"] = r.choice(TWO_WHEELERS)[1]
                ids["plate_text"] = g.fmt_plate(g.plate(district)) if r.random() < 0.8 else None
            if signal == "person":
                m = r.choice(members)
                accused = {"name": m["name"], "alias": m["alias"], "father_name": m["father"], "phone": None,
                           "status": r.choice(["known", "suspected"])}
            f = make_fir(g, gaz, crime, district, d, mo, ids, accused)
            firs.append(f)
            truth.append({"fir_id": f["fir_id"], "group_id": gid, "crime_type": crime})

    # ------------------------------------------------ unrelated FIRs, incl. decoys and a hub number
    hub = g.phone()
    hub_crimes = ["cyber_fraud_kyc", "fake_police_call", "job_scam"]
    for i in range(72):
        use_hub = i < 9                       # 3 unrelated FIRs in each of 3 crime types share one spoofed number
        crime = hub_crimes[i % 3] if use_hub else r.choice(CRIMES)
        district = r.choice(districts)
        d = g.day()
        decoy = r.random() < 0.25 and any(gp["crime"] == crime for gp in gangs)
        mo = next(gp["slots"] for gp in gangs if gp["crime"] == crime) if decoy else r.choice(MO_BANK[crime])
        ids = {}
        if crime in hub_crimes:
            ids["phone_text"] = g.fmt_phone(hub if use_hub else g.phone()) if r.random() < 0.85 or use_hub else None
            ids["upi"] = g.upi() if r.random() < 0.7 else None
        elif crime in ("atm_card_swap", "chain_snatching"):
            if r.random() < 0.5:
                desc, nm = r.choice(CARS if crime == "atm_card_swap" else TWO_WHEELERS)
                ids["vehicle_text"] = f"{desc} {nm} with {g.last4_phrase(f'{r.randrange(1000, 9999)}')}"
        elif crime == "vehicle_theft":
            ids["plate_text"] = g.fmt_plate(g.plate(district))
        f = make_fir(g, gaz, crime, district, d, mo, ids)
        firs.append(f)
        truth.append({"fir_id": f["fir_id"], "group_id": "NONE", "crime_type": crime})

    order = list(range(len(firs)))
    r.shuffle(order)
    return [firs[i] for i in order], [truth[i] for i in order], gangs


def write(out_dir: Path | None = None, seed=SEED) -> Path:
    out = Path(out_dir or settings.data_dir() / "heldout")
    from src.eval.freeze import guard_write   # a frozen benchmark is never rewritten
    guard_write(out)
    (out / "answer_key").mkdir(parents=True, exist_ok=True)
    firs, truth, gangs = generate(seed)
    (out / "firs.json").write_text(json.dumps(firs, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(out / "answer_key" / "ground_truth.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ["fir_id", "group_id", "crime_type"])
        w.writeheader()
        w.writerows(truth)
    (out / "answer_key" / "gang_profiles.json").write_text(json.dumps(gangs, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    p = write()
    firs = json.loads((p / "firs.json").read_text(encoding="utf-8"))
    gt = list(csv.DictReader(open(p / "answer_key" / "ground_truth.csv", encoding="utf-8")))
    gang_firs = sum(1 for t in gt if t["group_id"] != "NONE")
    print(f"wrote {len(firs)} FIRs to {p} ({gang_firs} in 8 gangs, {len(firs) - gang_firs} unrelated)")
