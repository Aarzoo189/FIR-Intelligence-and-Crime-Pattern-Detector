"""engine/config.py — single source of truth for engine tuning constants."""

# Evidence weights for the noisy-OR combination. MO wording never creates a
# link on its own (Rule 3); it is only added to a pair that already has hard
# evidence. 'analyst_confirmed' is a human decision, not machine evidence.
W = {
    "phone":              0.90,
    "upi":                0.90,
    "vehicle_reg":        0.85,
    "person_strong":      0.70,
    "vehicle_last4_desc": 0.55,
    "person_name":        0.30,
    "vehicle_last4":      0.25,
    "mo_support":         0.30,
    "analyst_confirmed":  1.00,
}

HARD_FEATURES = {"phone", "upi", "vehicle_reg", "person_strong", "person_name",
                 "vehicle_last4", "vehicle_last4_desc", "analyst_confirmed"}

STRONG = 0.80          # score >= STRONG  -> strong link
REVIEW = 0.50          # score >= REVIEW  -> review-tier link (joins cluster, flagged for an investigator)
ATTACH_MO_MIN = 0.30   # min MO similarity to suggest attaching an unlinked FIR to a cluster
HUB_MIN_TYPES = 3      # identifier seen across >= this many crime types is a hub
HUB_FACTOR = 0.3       # hub identifiers count at 0.3x weight
FATHER_SAME = 85       # father names at least this similar corroborate a name match
FATHER_DIFFERENT = 70  # below this they are two different people with the same name

ENGINE_VERSION = "engine_v2"


def tier(score: float) -> str:
    if score >= STRONG:
        return "strong"
    if score >= REVIEW:
        return "review"
    return "weak"
