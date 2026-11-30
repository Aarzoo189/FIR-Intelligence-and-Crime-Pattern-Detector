"""Linking rules on hand-built FIRs (no answer key, no store)."""
from src.engine.cluster import build_clusters
from src.engine.link import apply_decisions, excluded_identifiers, link


def fir(i, crime="job_scam", phones=(), upis=(), vregs=(), last4=(), vdesc=None, accused=None,
        district="Agra", date="2024-08-10"):
    return {
        "id": f"F{i}", "crime_type": crime, "district": district, "station": "S",
        "occurred": date + "T10:00:00", "narrative": "x", "property": {"value_inr": 100},
        "x": {"phones": list(phones), "upis": list(upis), "vehicle_regs": list(vregs),
              "vehicle_last4": list(last4), "vehicle_desc": vdesc},
        "accused": accused or [{"name": None, "alias": None, "father": None, "phone": None}],
    }


def links_of(firs, sim=None):
    pairs, hubs = link(firs, sim or {})
    return apply_decisions(pairs, {}, {f["id"] for f in firs})[0], hubs


def test_shared_phone_links_strongly():
    links, _ = links_of([fir(1, phones=["9000011111"]), fir(2, phones=["9000011111"])])
    assert len(links) == 1 and links[0]["score"] == 0.9 and links[0]["tier"] == "strong"


def test_mo_similarity_never_links_alone():
    sim = {("F1", "F2"): 0.99, ("F2", "F1"): 0.99}
    links, _ = links_of([fir(1), fir(2)], sim)
    assert links == []


def test_mo_adds_support_to_hard_evidence():
    sim = {("F1", "F2"): 0.9, ("F2", "F1"): 0.9}
    links, _ = links_of([fir(1, last4=["1234"]), fir(2, last4=["1234"])], sim)
    feats = {e["feature"] for e in links[0]["evidence"]}
    assert feats == {"vehicle_last4", "mo_support"}


def test_unknown_accused_never_links():
    links, _ = links_of([fir(1), fir(2)])  # both name=None
    assert links == []


def test_named_accused_links_and_father_makes_it_strong():
    a = [{"name": "Ravi Kumar", "alias": None, "father": "Mohan Lal", "phone": None}]
    links, _ = links_of([fir(1, accused=a), fir(2, accused=[dict(a[0])])])
    assert links[0]["evidence"][0]["feature"] == "person_strong"


def test_vehicle_reg_skipped_for_vehicle_theft():
    links, _ = links_of([fir(1, crime="vehicle_theft", vregs=["UP80CD2690"]), fir(2, vregs=["UP80CD2690"])])
    assert links == []


def test_hub_phone_is_down_weighted():
    fs = [fir(i, crime=c, phones=["9000099999"]) for i, c in enumerate(["job_scam", "cyber_fraud_kyc", "fake_police_call"])]
    links, hubs = links_of(fs)
    assert ("phones", "9000099999") in hubs
    assert all(l["score"] < 0.5 for l in links)


def test_decisions_reject_link_and_confirm_suggestion():
    fs = [fir(1, phones=["9000011111"]), fir(2, phones=["9000011111"]), fir(3)]
    pairs, _ = link(fs, {})
    dec = {("link", "F1|F2"): {"decision": "rejected", "analyst": "A", "reason": ""},
           ("suggestion", "F1|F3"): {"decision": "confirmed", "analyst": "A", "reason": "same gang"}}
    links, suppressed = apply_decisions(pairs, dec, {"F1", "F2", "F3"})
    assert [(l["a"], l["b"]) for l in links] == [("F1", "F3")]
    assert links[0]["evidence"][0]["feature"] == "analyst_confirmed"
    assert suppressed[0]["a"] == "F1" and suppressed[0]["b"] == "F2"


def test_suggestion_is_review_only_and_rejection_sticks():
    fs = [fir(1, phones=["9000011111"]), fir(2, phones=["9000011111"]), fir(3)]
    sim = {("F3", "F1"): 0.8, ("F3", "F2"): 0.5}
    links, _ = links_of(fs, sim)
    cl = build_clusters(fs, links, sim)
    assert cl[0]["members"] == {"F1", "F2"} and cl[0]["key"] == "F1"
    assert cl[0]["suggested"][0]["fir"] == "F3" and cl[0]["suggested"][0]["closest"] == "F1"
    cl = build_clusters(fs, links, sim, rejected_suggestions={("F1", "F3")})
    assert cl[0]["suggested"] == []


def person(name="Ravi Kumar", father=None, alias=None):
    return [{"name": name, "alias": alias, "father": father, "phone": None}]


def test_namesake_with_a_different_father_is_not_evidence():
    sim = {("F1", "F2"): 0.99}
    links, _ = links_of([fir(1, accused=person(father="Mohan Lal")), fir(2, accused=person(father="Suresh Yadav"))], sim)
    assert links == []


def test_name_match_survives_missing_or_misspelt_father():
    for other in (None, "Mohan Lall"):
        links, _ = links_of([fir(1, accused=person(father="Mohan Lal")), fir(2, accused=person(father=other))])
        assert len(links) == 1, other


def test_matching_alias_outweighs_a_father_mismatch():
    links, _ = links_of([fir(1, accused=person(father="Mohan Lal", alias="Kallu")),
                         fir(2, accused=person(father="Suresh Yadav", alias="Kallu"))])
    assert links[0]["evidence"][0]["feature"] == "person_strong"


def test_namesake_still_links_on_a_shared_phone():
    links, _ = links_of([fir(1, phones=["9000011111"], accused=person(father="Mohan Lal")),
                         fir(2, phones=["9000011111"], accused=person(father="Suresh Yadav"))])
    assert [e["feature"] for e in links[0]["evidence"]] == ["phone"]


def test_excluded_identifier_never_links():
    fs = [fir(1, upis=["shop@paytm"]), fir(2, upis=["shop@paytm"])]
    dec = {("identifier", "upi|shop@paytm"): {"decision": "rejected", "analyst": "A", "reason": "shop"}}
    pairs, _ = link(fs, {}, set(excluded_identifiers(dec)))
    assert pairs == {}
    dec[("identifier", "upi|shop@paytm")]["decision"] = "confirmed"
    assert excluded_identifiers(dec) == {}


def test_cluster_results_do_not_depend_on_set_order():
    """A tie between crime types in a gang is broken the same way every run."""
    fs = [fir("1", crime="job_scam", phones=["9000011111"]), fir("2", crime="cyber_fraud_kyc", phones=["9000011111"])]
    links, _ = links_of(fs)
    assert build_clusters(fs, links, {})[0]["crime_type"] == "job_scam"
