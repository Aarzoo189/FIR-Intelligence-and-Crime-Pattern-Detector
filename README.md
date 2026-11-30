# FIR Intelligence & Crime Pattern Detector

A local tool that reads police First Information Reports (FIRs), finds the ones that point to the same offenders, groups them into gangs, and puts every uncertain connection in front of an investigator. A local language model (via Ollama) reads the free-text narratives; deterministic code checks everything it says and does all the linking.

**In one line:** the model reads, code checks and connects, a person decides.

## Problem

Police FIR systems hold millions of digitised reports, but the useful detail, such as the phone number a fraudster called from, the UPI ID the money went to or the bike used in a snatching, sits inside free-text narratives in English and Hinglish. Pattern analysis is done by hand, one station at a time, so an offender who operates across districts is rarely connected. The goal is to surface those connections automatically, without the false accusations that loose text matching produces.

## What the tool does

- **Reads FIRs.** Regex rules extract phones, UPI IDs and number plates; a local LLM classifies the crime type (7 types) and extracts the modus operandi, quoting the narrative for every detail.
- **Checks the model.** Every quote must appear word for word in the FIR, and every phone, UPI ID and plate must actually be in the text. Rejected answers go back to the model once with the reasons. Nothing unchecked reaches the database.
- **Links FIRs on hard evidence only.** Shared phone, UPI ID, vehicle or named accused creates a link; similar wording can only strengthen an existing link. Each link shows its evidence, e.g. `0.93: same phone 9123465423, similar MO wording (0.62)`.
- **Finds gangs and repeat offenders.** Linked FIRs form gangs, with the phones, UPI IDs, vehicles and persons that recur inside each one.
- **Keeps a person in charge.** Uncertain links and wording-based suggestions go to a review queue. Confirmations and rejections are signed, permanent, and applied on the next run.
- **Shows station trends.** Monthly series with Poisson spike detection, crime mix, losses, and summaries that are rejected if they contain any number the code did not compute.
- **Works as a tool.** Add FIRs by file upload or form, run the model from the dashboard with live progress, check system status, all on one machine with no cloud service.

## How it works

```
FIR (file or form) ──► validate & store ──► rule extraction ──► LLM extraction ──► validator
                                                                   (Ollama)       (quotes, grounding,
                                                                                   taxonomy, unknowns)
                                                                                         │
 review queue ◄── gangs + suggestions ◄── links (noisy-OR over hard evidence) ◄──────────┘
      │
      └── investigator confirms / rejects ──► applied on the next engine run
```

| Shared evidence between two FIRs | Weight |
|---|---|
| same phone or UPI ID | 0.90 (0.27 if the number appears across 3+ crime types, e.g. a spoofed number) |
| same vehicle registration | 0.85 |
| same accused name and father's name or alias | 0.70 |
| same plate fragment and vehicle description | 0.55 |
| same accused name only | 0.30 |
| similar MO wording, **only on top of hard evidence** | +0.30 |

Score = 1 − ∏(1 − wᵢ). Links ≥ 0.80 are strong, 0.50–0.80 need review, and gangs are connected groups of links ≥ 0.50. Details: [docs/architecture.md](docs/architecture.md).

## Running it

Windows, Python 3.11+, and optionally [Ollama](https://ollama.com) with `qwen2.5:7b`.

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```
```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

The first sets up everything and builds the database; the second opens the dashboard at http://localhost:8000. Use a short project path such as `C:\dev\fir-intel`. Full guide, command-line equivalents and settings: [docs/setup-guide.md](docs/setup-guide.md).

## Evaluation

Two synthetic datasets with sealed answer keys, read only by `src/eval/`:

- **Development set:** 200 FIRs, 5 districts, 20 police stations, 10 planted gangs and 126 unrelated FIRs (including decoys that copy gang wording). The extraction rules were written against this set.
- **Held-out set:** 124 FIRs, 8 new gangs, generated separately (fixed seed) with new names and numbers, different wording, other phone/UPI/plate formats, bank UPI handles, a spoofed number shared across unrelated FIRs, and decoys. It was generated and scored once; the generator was not changed after seeing the scores.

| Measure | Development, rules | Development, rules + LLM | Held-out, rules | Held-out, rules + LLM |
|---|---|---|---|---|
| Gangs recovered (nothing unrelated mixed in) | 10 / 10 | 10 / 10 | 6 / 8 | 6 / 8 |
| Unrelated FIRs wrongly put in a gang | 0 | 0 | 0 | 0 |
| Precision of automatic links | 100% | 100% | 100% | 100% |
| Gang FIRs linked automatically | 44 / 74 | 44 / 74 | 20 / 52 | 20 / 52 |
| Review suggestions that were correct | 10 / 17 | 10 / 18 | 8 / 11 | 8 / 10 |
| Crime type correct | 199 / 200 | 200 / 200 | 77 / 124 (62%) | 116 / 124 (93.5%) |

LLM: `qwen2.5:7b` through Ollama on an RTX 4050 laptop GPU, about 30 s per FIR.

### Frozen datasets and the evaluation command

Both datasets are locked by `src/data/frozen_manifest.json` (SHA-256 of every FIR file and answer key, line endings normalised). The development set (200 FIRs) and the held-out benchmark (124 FIRs, with labels) must not change; enhanced synthetic data goes in a new directory.

```powershell
.venv\Scripts\python -m src.eval.freeze        # verify the datasets are intact
.venv\Scripts\python -m src.eval               # score development + held-out (keyword rules and trained classifier)
.venv\Scripts\python -m src.eval --llm         # also run the Ollama model (slow)
.venv\Scripts\python -m src.eval --compare src\eval\baselines\baseline.json   # diff against the saved baseline
```

The command refuses to run if a frozen file changed, scores in scratch databases (the real `.db` files are never touched), and exits with code 1 if any metric is worse than the saved baseline. The saved baseline is `src/eval/baselines/baseline.json`; see [docs/baseline.md](docs/baseline.md).

Two harder sets of 300 FIRs go further: `enhanced_v1` adds indirect, partial and overlapping gang connections and better decoys, and `enhanced_v1_imperfect` damages the same cases (missing fields, spelling variants, inconsistent identifiers). Score them with `python -m src.eval --dataset <name>`.

| Measure (trained classifier, no LLM) | Held-out | Enhanced | Enhanced, imperfect | Unseen patterns |
|---|---|---|---|---|
| Precision of automatic links | 100% | 100% | 100% | 89% |
| Recall of automatic links | 19% | 42% | 19% | 41% |
| Unrelated FIRs wrongly put in a gang | 0 | 0 | 0 | 6 |

`unseen_v1` (200 FIRs) holds new crime patterns. Its first, independent score was 88% precision with 8 unrelated FIRs grouped; the figures above include later fixes. The remaining wrong links come from a shop's UPI ID, which an investigator can exclude from linking, and a reused phone number. Imperfect data more than halves recall. See [docs/enhanced-dataset.md](docs/enhanced-dataset.md).

**What the numbers show**

- **Precision holds on the development and held-out sets, but not everywhere.** No unrelated FIR was pulled into a gang on either, including the decoys and the spoofed number, because linking needs hard evidence. The unseen set breaks this: a shop's UPI ID or a reused phone number can be mistaken for that evidence.
- **The rule classifier does not generalise.** Crime-type accuracy falls from 99.5% to 62% on new wording, because keyword rules only know the wording they were written for. The LLM fixes most of this: **93.5%** (116 / 124) on the held-out set, 96% for English and 89% for Hinglish narratives. 96 of the 124 model answers passed the validator; the other 28 FIRs kept the rule-based extraction.
- **The LLM does not change the gangs.** Linking runs on hard identifiers, which the rules already find, so gang recovery and precision are identical with and without the model. The model's value is in classification and in the MO details it extracts for investigators.
- **Recall is limited by design.** Gang FIRs that share no phone, UPI ID, vehicle or named accused with the rest of their gang are not linked automatically; they appear as review suggestions instead. Two held-out gangs (burglary and vehicle theft) leave no shared identifiers at all, so only named accused can connect them.
- **The model misses identifiers that the rules catch** (36 on the development set), so the engine uses the union of both. Both sources are checked against the narrative, so the union cannot add a false identifier.

## Design decisions

- **Not every identifier belongs to the accused.** Same-named people with different fathers are not linked, and an investigator can mark a shop, helpline or reused number as not the accused's.
- **Hard evidence only.** An early version linked FIRs by similar wording and reached only 24% precision, because decoy FIRs copy gang wording. Wording is now supporting evidence and a source of review suggestions, never a link on its own.
- **The model never writes directly.** Its output is schema-constrained JSON that must pass the validator. A rejected answer is retried once with the validator's reasons; after that the FIR keeps the rule-based extraction.
- **Local model.** FIR data is sensitive, so extraction runs on the same machine through Ollama; no data leaves it and no API key is needed.
- **Nothing is overwritten.** Every extraction, run, decision and summary is a new versioned row, and every write is audit-logged.
- **Stable gang keys.** A gang is keyed by its smallest FIR id, so investigator decisions survive re-runs.

## Limitations

- Synthetic data only. Real FIRs bring Devanagari script, spelling errors and scanned documents, which need OCR and a larger station gazetteer.
- Gangs that leave no shared identifiers can only be connected through review suggestions or named accused.
- The validator only accepts known UPI handle formats, so bank handles such as `@axisbank` are not used for linking yet.
- A 7B model on a laptop GPU takes about 30 seconds per FIR; a state-scale deployment would need a larger GPU or a hosted model behind the same validator.
- Analyst names are typed in, not authenticated; role-based logins are future work.

## Future work

- Devanagari support and OCR for scanned FIRs
- Wider identifier formats (all UPI handles, bank account numbers, IMEI numbers)
- Entity resolution for spelling variants of names
- Authentication and per-district access
- Evaluation on anonymised real FIRs

## Project structure

```
├── setup.ps1, run.ps1   # one-time setup and start
├── src/
│   ├── ingest/          # loading, validation, normalisation, rule extraction
│   ├── store/           # SQLite schema and the only SQL in the project
│   ├── engine/          # validator, linking, clustering, signatures, analytics
│   ├── llm/             # Ollama client, extraction and summary runners
│   ├── prompts/         # LLM prompts (plain text, editable)
│   ├── jobs.py          # background model jobs for the dashboard
│   ├── service.py       # use cases and guardrails shared by the API and LLM runner
│   ├── api/             # FastAPI backend
│   ├── dashboard/       # browser dashboard (HTML/CSS/JS, no build step)
│   ├── eval/            # scoring, held-out set generator (only code that reads answer keys)
│   ├── pipeline.py      # one-command batch run
│   └── data/            # development FIRs, reference data, held-out set, answer keys
├── tests/               # automated tests (pytest)
└── docs/                # architecture, setup guide, project rules, design history
```

## Tests

```powershell
.venv\Scripts\python -m pytest -q
```

The suite covers the validator, every linking rule, the pipeline numbers, investigator decisions, adding FIRs, background jobs (with a fake model), the API, the held-out generator, and a check that no code outside `src/eval/` references the answer keys.
