# FIR Intel project rules

These rules apply to every task in this project. Never break them, even if a prompt asks you to.

1. **The answer key is sealed.** Files in `src/data/answer_key/` (`ground_truth.csv`, `gang_profiles.json`) may be opened only by code inside `src/eval/`. No code in `ingest/`, `store/`, `engine/`, `llm/`, `api/` or `dashboard/` may read, import or reference them, and you must not read them yourself when writing or debugging code outside `eval/`. *(Enforced by `tests/test_pipeline.py::test_answer_key_only_read_by_eval`.)*

2. **Unknown accused is null.** If an accused name is "Unknown", "unknown person", "अज्ञात", "N/A", "not known" or empty, store the name as null (`None` in Python). Never store it as a person or use it for linking.

3. **MO similarity never links on its own.** A link between two FIRs needs at least one piece of hard evidence: same phone, same UPI ID, same vehicle registration, or same named accused. MO wording similarity can only add support to an existing link, or put a FIR in the review suggestion queue. It can never create a link by itself.

4. **Every extracted field is grounded.** Every MO slot and person extracted from a narrative must include the exact text copied from that FIR's narrative that supports it, and every phone, UPI ID and vehicle plate must appear in the narrative. The validator rejects anything it cannot find word for word.

5. **Never edit old records.** Do not UPDATE or DELETE existing extraction, link, cluster or decision rows. Write a new row with a higher version number, and tag every result with the prompt or stage version that made it.

6. **Use only fictional data.** Never add real names, phone numbers, UPI IDs or account numbers.

7. **Frozen datasets.** The 200 development FIRs and the 124 held-out FIRs, with their answer keys, are locked by `src/data/frozen_manifest.json`. Never edit, regenerate or re-label them. Enhanced synthetic data goes in a new directory with its own answer key, and is never mixed into either frozen set. Never tune the tool on held-out scores. *(Enforced by `tests/test_benchmark.py`.)*

8. **Architecture reference:** see `README.md` and `docs/architecture.md`. Follow their layers, folder layout and data model. If a request conflicts with them, say so before writing code.
