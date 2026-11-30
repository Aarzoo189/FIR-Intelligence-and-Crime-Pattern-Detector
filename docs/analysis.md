# Analysis of the original repository (commit ba11c84)

> This describes the first prototype, which used IBM Bob through an MCP server. Bob and the MCP
> server have since been removed; a local Ollama model now does the extraction (see `src/llm/`).

This is what was found before the rebuild, and what was done about each point.

## What already worked

Running `py pipeline.py data results.json` reproduced every number in the README:
65 links (39 strong, 24 review, 2 weak), 10 clusters, 17 offender signals, 10/10
gangs recovered with 0 unrelated FIRs pulled in, 100% link precision, 44/74 gang
FIRs auto-linked, 10/17 suggestions correct, crime type 199/200.

The core design is sound and was kept unchanged: hard evidence only creates
links, MO wording only adds support, hub identifiers are down-weighted,
vehicle-theft plates are excluded, and every link carries its reasons.
The classifier, MO similarity, weights and thresholds are byte-for-byte the same,
and a regression test pins the numbers above.

## Bugs that broke the Bob workflow

| # | Problem | Evidence | Fix |
|---|---|---|---|
| 1 | Bob never gets pending FIRs | After the first run, `seed_baseline` set all 200 FIRs to `extraction_complete`, so `get_pending_firs` returned nothing. On every later run, `upsert_fir` (`INSERT OR REPLACE`) reset all 200 to `awaiting_extraction`, including FIRs Bob had already done. Both states were confirmed in the DB. | The baseline no longer changes status; `upsert_fir` uses `ON CONFLICT DO UPDATE` and never touches status. Status flips to `extracted` only when Bob's extraction is accepted. |
| 2 | Bob could invent evidence | The validator checked the *format* of phones/UPI/plates but not that they occur in the narrative. One made-up phone creates a 0.90 link. | Grounding checks: every phone, UPI ID, plate and plate fragment must appear in the narrative (phones may also come from the accused field). The complainant's own phone is rejected. Applies to the rule baseline too (all 200 pass). |
| 3 | Bob's extraction was mostly discarded | The linker read the accused only from the raw FIR field; Bob's `people` and MO slots were never used. | Named accused that Bob finds in the narrative are merged into the FIR's accused list and used for linking. MO slots are shown in the dashboard. Person quotes must mention the person. |
| 4 | Investigator decisions had no effect | `review_suggestion` wrote a row nothing read. Decisions were keyed by `C01`-style labels that are renumbered each run. | Clusters get a stable key (smallest member FIR id). Decisions are applied on every run: confirmed suggestions/links add an `analyst_confirmed` link (a person's decision, not MO), rejected links are suppressed, rejected suggestions are not offered again. |

## Smaller issues

- `narrate()` hard-coded "between July 2024 and June 2025" → now uses the data's month range.
- The summary checker accepted any number appearing anywhere in the fact-sheet JSON (including version numbers) → now only the station's computed figures, years in range, and correct percentages.
- Only the first accused was used → all accused entries are kept.
- The weights dict was copied into `pipeline.py` → single source in `engine/config.py`.
- `pipeline.py` and `run_linking` each rebuilt the FIR list with their own copy of the logic → one `engine/workset.py`.
- `.bob/mcp.json` held a teammate's absolute path → workspace-relative.
- An 8,880-line generated `results.json` was committed → git-ignored; export with `--out`.
- 5 of 11 tests were skipped unless a DB happened to exist → tests build their own temp DB.
- Evaluation lived in `pipeline.py`, against Rule 1 → moved to `src/eval/harness.py`; a test fails if any other file mentions the answer key. The API shows aggregate scores only.

## Missing pieces the README promised

`api/`, `dashboard/`, `eval/`, `requirements.txt`, `.env.example`, the station-summary
prompt, `docs/`, and the `src/` layout. All are now present.

## Known limitations that remain

- Recall is limited by design: 30 of 74 gang FIRs share no hard evidence with their gang. They surface as review suggestions (10 of 17 correct), and an investigator's confirmation is what links them.
- The rule baseline was tuned on this dataset; a fresh test batch is still needed.
- Review-tier links (0.50–0.80) still join clusters automatically, as in the original, and are listed in the review queue for confirmation or rejection. Making them review-only would lower recall; that is a design trade-off left open.
- No authentication: the analyst name is self-declared.
