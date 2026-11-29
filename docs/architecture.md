# Architecture

```
   firs.json  /  Add FIRs page (upload or form)
                │  ingest/loader.py  (required fields, dates, gazetteer, de-dup, field checks)
                ▼
   ┌──────────────────────────── store/ (SQLite, insert-only results) ───────────────────────────┐
   │ firs ─ extractions ─ runs(snapshot) ─ links ─ clusters ─ offenders ─ station_stats          │
   │ summaries ─ decisions ─ eval_runs ─ audit_log                                               │
   └────────────────────────────────────────────────────────────────────────────────────────────┘
        ▲ rule baseline            ▲ LLM extractions            ▲ decisions          ▲ eval aggregates
        │ engine/seed_baseline     │ (validated)                │                    │
        │                          │                            │                    │
   engine/run.py:  workset → MO similarity → link → apply decisions → clusters → signatures → analytics
        │                                                                             │
        ▼                                                                             ▼
   src/service.py  (the use cases + guardrails)                               src/eval/harness.py
     ├── llm/                  ← local model via Ollama (python -m src.llm)     src/eval/heldout.py
     ├── jobs.py               ← background model jobs started from the dashboard  (only readers of
     └── api/main.py           ← dashboard/ (browser)                            the answer keys)
```

## Layers

| Layer | Files | Responsibility |
|---|---|---|
| Ingest | `src/ingest/` | Load and validate `firs.json`; normalise (Rule 2: unknown accused → `None`); rule extraction of phones, UPI IDs, plates with character spans. |
| Store | `src/store/` | The only SQL. Result tables are insert-only and versioned (Rule 5). `firs.status` is the one UPDATE, and it is audit-logged. |
| Engine | `src/engine/` | Validator, workset, MO similarity, linking, decisions, clustering, signatures, analytics, summary checking. Pure Python; reads/writes through `store/`. |
| Service | `src/service.py` | Use cases shared by the LLM runner and the dashboard, so both get the same guardrails. |
| LLM | `src/llm/`, `src/prompts/` | Ollama runner: prompts loaded from `src/prompts/`, schema-constrained JSON, validator feedback loop, retry budget. |
| Jobs | `src/jobs.py` | One background model job at a time (extraction or summaries), own DB connection, live progress, cancel between items. |
| API + dashboard | `src/api/`, `src/dashboard/` | FastAPI JSON + a no-build HTML/JS dashboard, including Add FIRs and Model pages. |
| Eval | `src/eval/` | Scores a run against an answer key and writes aggregates only. `generate_heldout.py` builds the held-out test set (fixed seed); `heldout.py` scores it in its own database. |

## How an FIR flows

1. **Ingest** stores the raw record with status `awaiting_extraction`, from `firs.json` or the Add FIRs page. New FIRs from the dashboard get extra field checks (dates not in the future, reported after occurred, HH:MM times, sensible age and value) and never overwrite an existing FIR id.
2. **Baseline** writes a `rule_baseline` extraction so the engine always has something to link on. Status is not changed.
3. **The LLM runner** (Model page or `python -m src.llm extract`) takes FIRs awaiting extraction and submits the model's answer through `submit_extraction`. The validator checks taxonomy, MO slots, quotes (Rule 4), unknown names (Rule 2) and that every identifier is really in the narrative. Accepted → status `extracted`. An LLM extraction outranks the baseline for that FIR.
   The engine uses the LLM's crime type, named accused and MO slots, and the **union** of the LLM's and the rules' identifiers (both are grounded in the narrative, so a model that skips a phone cannot lose a link).
4. **Engine run** (after each LLM batch, from the dashboard, or `python -m src.pipeline`) rebuilds the workset from the best extraction per FIR, links, applies investigator decisions, clusters and stores a new versioned snapshot.
5. **Investigators** confirm or reject review-tier links and MO suggestions on the dashboard. Decisions are signed, insert-only, and applied on the next run.

## Linking

Each pair of FIRs that shares a block key (phone, UPI ID, plate, plate fragment, or a known accused name) gets features:

| Feature | Weight |
|---|---|
| same phone / UPI ID | 0.90 (×0.3 if the identifier is a hub across ≥ 3 crime types) |
| same vehicle registration (not for vehicle-theft FIRs) | 0.85 |
| same accused + matching father or alias | 0.70 |
| same plate fragment + same vehicle description | 0.55 |
| same accused name only | 0.30 |
| same plate fragment only | 0.25 |
| MO wording ≥ 0.30, **only on a pair that already has one of the above** | 0.30 |
| investigator confirmed | 1.00 |

Score = noisy-OR = 1 − ∏(1 − wᵢ). Strong ≥ 0.80, review ≥ 0.50, weak below. Clusters are connected components over links ≥ 0.50, keyed by their smallest member FIR id.

Suggestions: an FIR with no links is suggested to a cluster when it has the same crime type, falls inside the cluster's date range, is in a district the cluster already covers, has a compatible vehicle description, and MO similarity ≥ 0.30. Suggestions never join a cluster on their own.

## Guardrails at a glance

| Guardrail | Where |
|---|---|
| Answer key read only by `eval/` | `tests/test_pipeline.py::test_answer_key_only_read_by_eval` |
| Unknown accused never stored or linked | `ingest/normalize.py`, `engine/validator.py`, `engine/link.py` |
| MO never links alone | `engine/link.py` + `tests/test_linking.py` |
| Every quote found word-for-word | `engine/validator.py` |
| Every identifier found in the narrative | `engine/validator.py` |
| Summaries only use computed numbers | `engine/summary_check.py` |
| Results never edited | `store/schema.sql`, `store/db.py` (insert-only), versioned runs |
| Every write audited | `service.py` → `audit_log` |

## Evaluation design

Two answer keys, both read only by `src/eval/`:

| Set | FIRs | Purpose |
|---|---|---|
| Development (`src/data/firs.json`) | 200, 10 gangs | The rules were written against it; shows the method works when tuned |
| Held-out (`src/data/heldout/`) | 124, 8 gangs | Generated separately with a fixed seed: new names, numbers, wording, phone/UPI/plate formats, a spoofed hub number and decoys. Shows how the tool does on FIRs it was not tuned on |

The held-out generator was written and run once before scoring, and was not changed after the scores were seen. A test checks that the committed held-out files are exactly what the fixed seed produces.
