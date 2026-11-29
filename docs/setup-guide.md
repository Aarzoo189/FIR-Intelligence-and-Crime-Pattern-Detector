# Setup guide

Python 3.11 or newer. Commands are shown for Windows PowerShell; on macOS/Linux use
`source .venv/bin/activate` and `python3`.

## 1. Install

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

> Windows tip: if `python -m venv` fails with `No module named 'pip._internal.utils'`,
> the project path is too long. Clone into a short path such as `C:\dev\fir-intel`.

## 2. Build the store

```powershell
python -m src.pipeline
```

This ingests `src/data/firs.json`, seeds the rule baseline, runs the engine and scores
the run. Expected output on the 200-FIR dataset:

```
run v1: clusters=10 offenders=17 links={'total': 65, 'strong': 39, 'review': 24, 'weak': 2}
crime_type=0.995 auto={'precision': 1.0, 'recall': 0.384, 'f1': 0.555} ...
suggestions 10/17  none_in_clusters=0  gang firs linked 44/74  gangs recovered 10/10
```

Running it again is safe: nothing is re-seeded, FIR status is preserved, and a new
run version is added. Add `--out results.json` for a JSON export, or `--db other.db`
for a separate store.

## 3. Dashboard

```powershell
uvicorn src.api.main:app --reload
```

Open http://localhost:8000. Enter your name in **Analyst** (top right) before confirming
or rejecting anything; every decision is signed and triggers a re-run.

API docs: http://localhost:8000/docs

## 4. Connect Bob (MCP)

`.bob/mcp.json` is already set up. It starts:

```powershell
python -m src.mcp_server.server
```

In Bob, try:

> Call get_reference, then take 10 FIRs from get_pending_firs and extract each one
> following src/prompts/extraction.md. Submit each with submit_extraction, fix any
> rejection once, then call run_linking.

> For every station in Agra, write a summary following src/prompts/station_summary.md.

## 4b. Or use a local model with Ollama (no Bob needed)

Install Ollama from https://ollama.com, then:

```powershell
ollama pull qwen2.5:7b
python -m src.llm status
python -m src.llm extract --n 20        # extract 20 pending FIRs, then re-link
python -m src.llm summarize --district Agra
```

The model goes through exactly the same validator as Bob. When an answer is rejected,
the validator's reasons are sent back and the model gets one chance to fix it. A FIR
that still fails keeps its rule-baseline extraction and is skipped on later runs
(`--retry-failed` tries again). Every attempt is stored and audit-logged.

Measured on an RTX 4050 (6 GB) with `qwen2.5:7b`: about 25–60 s per FIR, so all 200
take roughly 2 hours. Run it in batches; progress is saved after every FIR. Other
pulled models work too: `--model llama3.1:8b`.

## 5. Score and test

```powershell
python -m src.eval.harness
python -m pytest -q
```

## Reset

Delete `fir_intel.db` (and `-wal`/`-shm` files) and run step 2 again.
