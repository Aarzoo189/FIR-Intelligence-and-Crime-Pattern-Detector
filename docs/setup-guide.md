# Setup guide

Windows, Python 3.11 or newer. [Ollama](https://ollama.com) is optional: without it the
tool runs on the rule-based extractor, and the Model page tells you it is offline.

> Put the project in a short path such as `C:\dev\fir-intel`. Very long paths make
> `python -m venv` fail on Windows. Avoid OneDrive folders for the database.

## Quick start (two commands)

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```
```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

`setup.ps1` finds Python, creates `.venv`, installs `requirements.txt`, creates `.env`,
checks Ollama and the model, and builds `fir_intel.db` from `src/data/firs.json`.
Add `-PullModel` to download the model (about 4.7 GB) if it is missing.

`run.ps1` starts the dashboard at http://localhost:8000 and opens your browser.
Options: `-Port 8080`, `-NoBrowser`. Stop it with Ctrl+C.

## Using the tool

| Page | What you do there |
|---|---|
| **Overview** | Totals, top review items, monthly trend, crime mix, biggest gangs, station spikes |
| **Gangs** | Each gang's link network (hover a line for its evidence), signatures, victims, suggestions |
| **Review** | Confirm or reject uncertain links and suggested gang members. Enter your name in **Analyst** first; every decision is signed and the engine re-runs |
| **Offenders** | Phones, UPI IDs, vehicles and persons that repeat inside a gang |
| **Stations** | Monthly series with spikes, crime mix and a summary per station |
| **FIRs** | Search and filter; each FIR shows its narrative with the evidence highlighted |
| **Add FIRs** | Upload a JSON file of FIRs or fill in one FIR; each record is validated, stored, rule-extracted and linked |
| **Model** | Ollama status, start an extraction or summary job, watch progress, cancel, re-run linking; accuracy and trained models (collapsed) |
| **Activity** | Engine runs, investigator decisions and the audit log |

## Command line (same features, no browser)

Activate the environment first: `.venv\Scripts\activate`

```powershell
python -m src.pipeline                        # ingest firs.json, rule baseline, link, score
python -m src.llm status                      # is Ollama reachable, which models
python -m src.llm extract --n 20              # LLM extraction for 20 waiting FIRs, then re-link
python -m src.llm summarize --district Agra   # LLM station summaries
python -m src.eval                            # frozen datasets: rules and trained classifier
python -m src.eval.harness                    # score the latest run on the development set
python -m src.eval.heldout                    # score on the held-out set (rules only)
python -m src.eval.heldout --llm              # ... and with the LLM (about 1 hour)
python -m pytest -q                           # tests
uvicorn src.api.main:app --reload             # dashboard without run.ps1
```

`python -m src.pipeline` is safe to repeat: existing FIRs keep their status, nothing is
re-seeded, and each run is a new version. `--out results.json` exports a run.

## Language model settings (`.env`)

| Setting | Default | Meaning |
|---|---|---|
| `OLLAMA_MODEL` | `qwen2.5:7b` | model used for extraction and summaries |
| `OLLAMA_NUM_CTX` | `4096` | context size; 4096 keeps a 7B model on a 6 GB GPU |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama server |
| `FIR_INTEL_DB` | `fir_intel.db` | database file |

Measured on an RTX 4050 (6 GB) with `qwen2.5:7b`: about 25–60 s per FIR. Progress is
saved after every FIR, so long runs can be done in batches. The prompts are plain files in
`src/prompts/`; edit them without touching code.

## Reset

Stop the dashboard, delete `fir_intel.db` (and its `-wal`/`-shm` files) and run
`run.ps1` again; it rebuilds the database.
