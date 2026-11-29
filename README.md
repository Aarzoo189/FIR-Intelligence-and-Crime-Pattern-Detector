# 🚀 FIR Intelligence & Crime Pattern Detector

> Bob-powered detection of repeat offenders hidden across district FIRs.

## 👥 Team

| Field | Value |
| --- | --- |
| Team Name | Cyberpuff Girls |
| Track | AI |
| Team Lead | Kritika Bhardwaj — kritikabharadwaj2310@gmail.com |
| Members | Aarzoo Jain, Ananya Bhardwaj |

## 🎯 Problem Statement

UP Police's CCTNS holds over 3 crore digitized FIRs, but no language-analysis layer reads them, so pattern analysis is done by hand, one station at a time. Serial offenders evade detection for years because a case in one district is never connected to a case in another. Analysts have the data, but no way to see the links hidden inside free-text FIR narratives.

## 💡 Solution

IBM Bob reads each FIR, classifies the crime and extracts the accused, identifiers and modus operandi, quoting the narrative for every field. Python code validates Bob's work, then links FIRs that share hard evidence: phone numbers, UPI IDs, vehicles or named accused. Linked FIRs form gang clusters with repeat-offender signatures and station-level trends. Bob reaches the data only through our MCP server, which checks every submission. Uncertain links and wording-based suggestions go to an investigator, whose signed decision is applied on the next run.

**Design in one line:** Bob reads. Code checks and connects. A person decides.

## ✨ Key Features

- **Bob-powered extraction with grounding.** Every MO slot and person carries a word-for-word quote, and every phone, UPI ID and plate must really appear in the narrative, so Bob cannot invent a link.
- **Evidence-based gang detection.** Noisy-OR over weighted hard evidence; MO wording only supports. Every link explains itself, e.g. `0.93: same phone 9123465423, similar MO wording (0.62)`.
- **Investigator in the loop.** A review queue for review-tier links and MO suggestions. Confirm/reject decisions are signed, insert-only, survive re-runs (stable cluster keys) and change the next run's clusters.
- **Repeat-offender signatures.** Phones, UPI IDs, vehicles and persons seen in 2+ FIRs of a gang, ranked by FIR count, districts and recency.
- **Station trends.** Monthly series with Poisson spike detection; summaries are rejected if they contain any number the engine did not compute.
- **Bob or a local model.** The same extraction and summary jobs run on a local Ollama model (`python -m src.llm`), through the same validator and feedback loop. No cloud and no API key: FIR data never leaves the machine.
- **Dashboard.** Overview, gang network graphs, review queue, offenders, stations, FIR search with highlighted evidence, and a full activity/audit view.

## 🛠️ Tech Stack

| Category | Technologies |
| --- | --- |
| Languages | Python, HTML/JavaScript |
| Frameworks | FastAPI, Model Context Protocol Python SDK, networkx, scikit-learn, SciPy, rapidfuzz |
| IBM Technologies | IBM Bob (extraction and summaries via MCP); IBM Granite on watsonx.ai planned for scale |
| Database | SQLite (PostgreSQL planned for deployment) |

## 📁 Repository Structure

```
├── src/
│   ├── ingest/          # loader, normaliser, rule extractors (phones, UPI IDs, vehicles)
│   ├── store/           # SQLite schema + the only SQL in the project
│   ├── engine/          # validator, workset, MO similarity, linking, clustering, analytics
│   ├── service.py       # use cases + guardrails shared by MCP and API
│   ├── mcp_server/      # FIR Intelligence MCP server (Bob's only door)
│   ├── llm/             # local LLM runner via Ollama (alternative to Bob)
│   ├── api/             # FastAPI backend
│   ├── dashboard/       # investigator dashboard (no build step)
│   ├── eval/            # evaluation harness (only code that reads the answer key)
│   ├── prompts/         # Bob prompts: extraction, station summary
│   ├── pipeline.py      # one-command offline run
│   └── data/            # firs.json, reference files, answer_key/
├── tests/               # 46 tests: validator, linking, pipeline, decisions, API, MCP, Ollama
├── docs/                # analysis, architecture, setup guide
├── .bob/                # Bob MCP config + project rules
└── requirements.txt
```

## ⚡ How to Run

```powershell
python -m venv .venv
.venv\Scripts\activate                     # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                     # macOS/Linux: cp

python -m src.pipeline                     # ingest, baseline, engine run, score
uvicorn src.api.main:app --reload          # dashboard at http://localhost:8000
python -m src.mcp_server.server            # MCP server for Bob (.bob/mcp.json starts it for you)
python -m src.llm extract --n 20           # ...or use a local Ollama model instead of Bob
python -m pytest -q                        # tests
```

Details: [docs/setup-guide.md](docs/setup-guide.md).

## 📊 Results

On the 200-FIR synthetic dataset (5 UP districts, 20 police stations, 10 planted gangs, 126 unrelated FIRs including decoys), with the rule baseline standing in for Bob:

| Measure | Result |
| --- | --- |
| Planted gangs recovered as their own cluster | 10 of 10 |
| Unrelated FIRs wrongly put into a gang | 0 of 126 |
| Precision of automatic links | 100% |
| Gang FIRs linked automatically | 44 of 74 |
| Review suggestions that were correct | 10 of 17 |
| Crime type correct | 199 of 200 |

**With a local LLM** (`qwen2.5:7b` via Ollama on an RTX 4050, all 200 FIRs): 162 extractions passed the validator (81%; 51 of them only after the model fixed a rejected first answer). The other 38 keep the rule baseline. Crime type became 200 of 200 correct (the model fixed the one Hinglish FIR the rules got wrong). Gangs, links and precision stayed identical: hard identifiers drive linking, and the model skipped 36 identifiers that the rules found, which the identifier union covered. The model also filled 907 MO slots, every one quoted from the narrative. Most rejections were invented or partial number plates and quotes that were not word-for-word. Median time about 30 s per FIR.

The rule-baseline numbers match the original prototype exactly; `tests/test_pipeline.py` pins them. Each confirmed correct suggestion raises gang recall further. Update this table after a Bob extraction run.

## ⚠️ Known Limitations

- **Synthetic data only.** Real FIRs bring Devanagari, spelling errors and scans; that needs OCR and a larger gazetteer.
- **Recall is limited by design.** 30 of 74 gang FIRs share no hard evidence with their gang. They go to human review instead of being guessed, because wording alone gave 24% precision against the decoys.
- **Baseline rules were tuned on this data.** A fresh test batch is still needed.
- **A local 7B model is slow on a laptop GPU** (about 25–60 s per FIR on an RTX 4050). Fine for a demo batch; scale needs a bigger GPU or a hosted model behind the same validator.
- **Bob works in batches through the IDE.** Scale would run the same prompt and validator behind a model API (Granite on watsonx).
- **No authentication.** Analyst names are self-declared; role-based district logins are future work.

## 🏅 What We're Most Proud Of

**Links that can be trusted and explained.** Our first attempt linked FIRs by similar wording and reached 24% precision, because decoy FIRs copy gang wording on purpose. Now only hard evidence creates links. All 10 gangs are found, 0 of 126 unrelated FIRs are pulled in, and every link shows its evidence.

**Guardrails around Bob.** Every fact Bob extracts must quote the FIR. Every identifier must be in the narrative. Crime types come from a fixed list. Summaries with an uncomputed number are rejected. Every write is versioned and audit-logged. Bob's mistakes cannot reach the database.

See [docs/analysis.md](docs/analysis.md) for what changed from the first prototype and why.
