# Enhanced synthetic datasets

Two extra sets of 300 FIRs and one independent test of 200, separate from the frozen development (200) and held-out (124) sets.
None is frozen yet. No phone, UPI ID, plate or FIR id is shared with the frozen sets (tested).

| Set | Generator (fixed seed) | What it tests |
|---|---|---|
| `src/data/enhanced_v1/` | `src/eval/generate_enhanced.py` (2027) | complex patterns and better decoys |
| `src/data/enhanced_v1_imperfect/` | `src/eval/generate_imperfect.py` (2028) | the same cases with damaged data |

```powershell
.venv\Scripts\python -m src.eval --dataset enhanced_v1
```

```powershell
.venv\Scripts\python -m src.eval --dataset enhanced_v1_imperfect
```

## Stage 1: patterns and decoys

| Part | FIRs | Purpose |
|---|---|---|
| 14 gangs in 9 patterns | 88 | indirect, partial and overlapping connections |
| Decoys (labelled NONE) | 29 | unrelated FIRs that share some identifier or wording |
| Background FIRs | 183 | unrelated, with unrelated identifiers |

Gang patterns: `chain_mixed` (A-B phone, B-C UPI, C-D named accused, no identifier common to the whole gang),
`partial` (each FIR mentions at most one pooled identifier), `mule` (one mule UPI ID in ~60% of FIRs),
`person_only` (named accused only), `multicrime` (one gang, two crime types), `vehicle` (last four digits,
vehicle type, a full plate in two FIRs), `split_geo` (three districts, two linked FIRs), `longspan`
(ten months, three pairs that share nothing with each other), `overlap_pair` (two different gangs,
identical wording, same districts, overlapping dates).

Decoys (`role` column in `ground_truth.csv`): `decoy_same_name` (4), `decoy_near_phone` (3),
`decoy_last4_diff` (2), `decoy_last4_same` (2), `decoy_hub_upi` (6), `decoy_mo_copy` (12).

## Stage 2: data imperfections

Same FIR ids and labels as stage 1; only the records are damaged. Each change is logged in
`answer_key/imperfections.csv`.

- **Missing fields:** time of occurrence, complainant age, occupation, father's name and phone,
  loss value, accused father's name.
- **Spelling variations:** accused names ("Rakesh" to "Raakesh") and about 4% of narrative words.
- **Inconsistent identifiers:** phones, UPI IDs, plates and "ending 1234" rewritten in other styles;
  a few phone numbers partly masked.

## Scores

Rules and ML give the same linking result here, except where noted.

| Measure | Stage 1 | Stage 2 (imperfect) |
|---|---|---|
| Crime type accuracy (rules / ML) | 0.697 / 0.983 | 0.697 / 0.983 |
| Auto links: precision | 1.000 | 1.000 |
| Auto links: recall (rules / ML) | 0.423 / 0.423 | 0.197 / 0.188 |
| Gangs recovered (pure) | 13 / 14 | 13 / 14 |
| Gang FIRs linked automatically (rules / ML) | 59 / 88 | 48 / 47 |
| Unrelated FIRs put in a gang | 0 | 0 |

Each kind of damage applied alone (ML mode; one run with one seed, so treat small gaps as noise):

| Damage | Precision | Recall | Gang FIRs linked | Unrelated in a gang |
|---|---|---|---|---|
| none (stage 1) | 1.000 | 0.423 | 59 | 0 |
| missing fields | 0.902 | 0.423 | 59 | **2** |
| masked phones | 1.000 | 0.423 | 59 | 0 |
| spelling | 1.000 | 0.238 | 53 | 0 |
| identifier formats | 1.000 | 0.305 | 47 | 0 |

## What it shows

- **Namesakes (fixed).** At first, three `decoy_same_name` FIRs joined gangs: a name match plus similar
  wording was enough to link. Two same-named accused with clearly different fathers are now treated as two
  people (`FATHER_DIFFERENT` in `engine/config.py`), unless a recorded alias also matches.
- **The fix depends on the father's name being recorded.** When it is missing, two of those wrong links
  come back.
- **Recall falls by more than half with imperfect data**, from spelling variation and identifier formats.
- **Rule extraction limits.** Bank-handle UPI IDs (`@axisbank`, `@sbi`, `@hdfcbank`) are not read,
  so the `mule` gang E05 links nothing. Phones written as `700 005 6191` are not read, which leaves
  gang E12 with one linked pair. `ending in 1234` and `last four digits 1234` are not read by the plate rule.
- **Hard decoys by design.** `decoy_last4_same` matches the gang in vehicle, digits and crime, and differs
  only in district and date. `decoy_hub_upi` is one UPI ID across unrelated crimes; in real data
  that could also mean a shared mule account.
- Hub UPI, near-miss phones and same-last-four decoys did not create links.

## Independent test: unseen crime patterns

`src/data/unseen_v1/` (200 FIRs, generator `src/eval/generate_unseen.py`, seed 2029) has new schemes,
new wording and new ways of connecting a gang. It was written without running the tool on it, scored
once, and not changed afterwards (a test pins the files to the generator). Its author knows how the tool
works, so it is unseen by the rules and models, not a blind test by a third party.

```powershell
.venv\Scripts\python -m src.eval --dataset unseen_v1
```

| Measure | Rules | ML |
|---|---|---|
| Crime type accuracy | 0.670 | 0.945 |
| Auto links: precision / recall | 0.824 / 0.409 | 0.875 / 0.409 |
| Auto + suggestions: precision / recall | 0.271 / 0.423 | 0.388 / 0.467 |
| Gangs recovered (pure) | 4 / 8 | 5 / 8 |
| Gang FIRs linked automatically | 26 / 50 | 26 / 50 |
| Unrelated FIRs put in a gang | 8 | 8 |

By gang pattern (ML mode):

| Pattern | FIRs | Linked automatically | Why |
|---|---|---|---|
| bank_account | 6 | 6 | linked, although account numbers are not read as identifiers |
| escalation (three crime types) | 9 | 8 | shared UPI ID and phone |
| record_phone | 6 | 4 | every FIR that records the phone |
| phone_handover | 7 | 3 | most of the chain of numbers is missed |
| name_forms | 5 | 2 | initials and dropped middle names are not matched |
| call_handle | 6 | 0 | video-call IDs are not read |
| alias_only | 5 | 0 | a nickname alone is not evidence |
| marked_man | 6 | 0 | physical descriptions are not read |

The eight unrelated FIRs wrongly grouped were four quoting the same shop's UPI ID, two sharing a number
reused more than a year later, and two namesakes of a gang member. The official helpline and the
borrowed nickname created no links.

### After the fixes

The tables above are the first, independent scoring. The namesake and shared-identifier fixes came after
it, so for those two errors this set is no longer unseen.

| Measure | Rules | ML |
|---|---|---|
| Auto links: precision / recall | 0.889 / 0.409 | 0.889 / 0.409 |
| Auto + suggestions: precision / recall | 0.341 / 0.423 | 0.413 / 0.467 |
| Gangs recovered (pure) | 5 / 8 | 5 / 8 |
| Unrelated FIRs put in a gang | 6 | 6 |

The shop UPI ID cannot be told apart from a gang's mule account by the data alone, so it is not removed
automatically. An investigator marks it **Not the accused's** on the Offenders or gang page; the decision
is signed, logged and reversible, and the identifier stops linking FIRs. Doing that for the shop ID in
this set gives precision 0.982 and 2 unrelated FIRs (the reused number), with the same recall.

Review suggestions are poor here: only 1 is correct. (An earlier version of the scorer also counted
unrelated FIRs suggested to a group of unrelated FIRs as correct.)

## Next

1. Review the data, then freeze the extra sets in `frozen_manifest.json`.
2. Use `enhanced_v1` and `enhanced_v1_imperfect` to develop fixes. Keep `unseen_v1` and the held-out
   set for judging only.
