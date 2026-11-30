"""Validator: Rule 2, Rule 4, taxonomy, and identifier grounding."""
import copy

from src.engine.validator import check

RAW = {
    "fir_id": "TEST-001-2024", "district": "Lucknow", "police_station": "Hazratganj",
    "date_reported": "2024-08-04", "date_occurred": "2024-08-02",
    "sections": ["BNS 308(2)"],
    "complainant": {"name": "Test Complainant", "age": 45, "gender": "F", "phone": "7000028922"},
    "accused": [{"name": "Unknown", "status": "unknown", "phone": None}],
    "property": {"type": "cash (online transfer)", "value_inr": 366500},
    "narrative": ("The complainant received a call from mobile number 98765 29973 on 02-08-2024. "
                  "The caller posed as a customs officer and said that the complainant's Aadhaar was "
                  "linked to a money laundering case. Accused Ravi Kumar urf Kallu kept the complainant on a "
                  "video call. The complainant transferred Rs 366,500 to UPI ID jobs22@ybl from 7000028922."),
}

VALID = {
    "crime_type": "fake_police_call",
    "crime_type_conf": 0.9,
    "mo_slots": {"authority_claimed": {"value": "customs officer", "quote": "posed as a customs officer"}},
    "identifiers": {"phones": ["9876529973"], "upis": ["jobs22@ybl"], "vehicle_regs": [],
                    "vehicle_last4": [], "vehicle_desc": None},
    "people": [{"name": "Ravi Kumar", "alias": "Kallu", "father_name": None, "role": "accused",
                "quote": "Accused Ravi Kumar urf Kallu"}],
}


def variant(**changes):
    d = copy.deepcopy(VALID)
    for path, v in changes.items():
        node = d
        keys = path.split("__")
        for k in keys[:-1]:
            node = node[k]
        node[keys[-1]] = v
    return d


def reasons_for(payload, source="llm"):
    ok, reasons = check(RAW, payload, source)
    return ok, " | ".join(reasons)


def test_valid_extraction_passes():
    assert check(RAW, VALID) == (True, [])


def test_quote_not_in_narrative():
    ok, r = reasons_for(variant(mo_slots={"authority_claimed": {"value": "x", "quote": "posed as a CBI officer"}}))
    assert not ok and "quote not found" in r


def test_quote_whitespace_and_case_insensitive():
    ok, _ = reasons_for(variant(mo_slots={"authority_claimed": {"value": "x", "quote": "Posed   as a\nCustoms officer"}}))
    assert ok


def test_unknown_crime_type():
    ok, r = reasons_for(variant(crime_type="arson"))
    assert not ok and "unknown crime_type" in r


def test_slot_not_allowed_for_crime_type():
    ok, r = reasons_for(variant(mo_slots={"getaway_vehicle": {"value": "bike", "quote": "video call"}}))
    assert not ok and "not allowed" in r


def test_bad_phone_format():
    ok, r = reasons_for(variant(identifiers__phones=["12345"]))
    assert not ok and "not a canonical" in r


def test_hallucinated_phone_rejected():
    ok, r = reasons_for(variant(identifiers__phones=["9123465423"]))
    assert not ok and "does not appear" in r


def test_victim_phone_rejected():
    ok, r = reasons_for(variant(identifiers__phones=["7000028922"]))
    assert not ok and "complainant's own number" in r


def test_hallucinated_upi_rejected():
    ok, r = reasons_for(variant(identifiers__upis=["other99@ybl"]))
    assert not ok and "does not appear" in r


def test_uppercase_upi_rejected():
    ok, r = reasons_for(variant(identifiers__upis=["JOBS22@ybl"]))
    assert not ok and "lowercase" in r


def test_vehicle_reg_with_spaces_rejected():
    ok, r = reasons_for(variant(identifiers__vehicle_regs=["UP 80 CD 2690"]))
    assert not ok and "no spaces" in r


def test_unknown_accused_rejected():
    ok, r = reasons_for(variant(people=[{"name": "Unknown", "role": "accused", "quote": "Accused Ravi Kumar"}]))
    assert not ok and "Rule 2" in r
    ok, r = reasons_for(variant(people=[{"name": "अज्ञात", "role": "accused", "quote": "x"}]))
    assert not ok and "Rule 2" in r


def test_person_quote_must_mention_person():
    ok, r = reasons_for(variant(people=[{"name": "Suresh Pal", "role": "accused", "quote": "posed as a customs officer"}]))
    assert not ok and "does not mention" in r


def test_bad_role_and_conf():
    ok, r = reasons_for(variant(crime_type_conf=1.7, people=[{**VALID["people"][0], "role": "boss"}]))
    assert not ok and "between 0 and 1" in r and "role must be" in r


def test_missing_keys_reports_all():
    ok, reasons = check(RAW, {"crime_type": "arson"})
    assert not ok and len(reasons) >= 2


def test_baseline_skips_quotes_but_not_grounding():
    no_quotes = variant(mo_slots={"authority_claimed": {"value": "x"}}, people=[])
    assert check(RAW, no_quotes, source="rule_baseline")[0]
    assert not check(RAW, variant(identifiers__phones=["9123465423"], people=[]), source="rule_baseline")[0]
