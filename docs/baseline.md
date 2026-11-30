# Baseline metrics

Frozen state: 200 development FIRs, 124 held-out FIRs, answer keys unchanged
(hashes in `src/data/frozen_manifest.json`).
Reproduce: `python -m src.eval` (scratch databases, under a minute).
Saved numbers: `src/eval/baselines/baseline.json`.

Two modes are scored. **Rules** uses only the keyword rules. **ML** is the app's default:
the trained crime classifier. The classifier was trained on the development set, so its
development score is in-sample; judge it on the held-out column.

| Measure | Dev, rules | Dev, ML | Held-out, rules | Held-out, ML |
|---|---|---|---|---|
| Crime type accuracy | 0.995 | 1.000 | 0.621 | 0.976 |
| Auto links: precision | 1.000 | 1.000 | 1.000 | 1.000 |
| Auto links: recall | 0.384 | 0.384 | 0.194 | 0.194 |
| Auto links: F1 | 0.555 | 0.555 | 0.324 | 0.324 |
| Auto + suggestions: precision | 0.741 | 0.710 | 0.753 | 0.865 |
| Auto + suggestions: recall | 0.616 | 0.616 | 0.413 | 0.413 |
| Auto + suggestions: F1 | 0.673 | 0.659 | 0.533 | 0.559 |
| Gangs recovered (pure) | 10 / 10 | 10 / 10 | 6 / 8 | 6 / 8 |
| Gang FIRs linked automatically | 44 / 74 | 44 / 74 | 20 / 52 | 20 / 52 |
| Correct review suggestions | 10 | 10 | 8 | 8 |
| Unrelated FIRs put in a gang | 0 | 0 | 0 | 0 |

## Rules + LLM (qwen2.5:7b), from earlier recorded runs

These were run on top of the keyword rules, before the trained classifier existed, and
have not been re-run. `python -m src.eval --llm --save --label baseline_llm` reproduces the
current setup (ML + LLM) on a machine with Ollama.

| Measure | Development (200) | Held-out (124) |
|---|---|---|
| Crime type accuracy | 1.000 (200/200) | 0.935 (116/124) |
| Auto links: precision / recall | 1.000 / 0.384 | 1.000 / 0.194 |
| Auto + suggestions: precision / recall | 0.710 / 0.616 | 0.810 / 0.413 |
| Gangs recovered (pure) | 10 / 10 | 6 / 8 |
| Correct review suggestions | 10 / 18 | 8 / 10 |

## What to protect and what to improve

- Protect: precision of automatic links stays 1.000 and unrelated FIRs in gangs stays 0.
  `python -m src.eval --compare src/eval/baselines/baseline.json` exits 1 if any metric gets worse.
- Weakest number, so the target for improvement: automatic recall (0.384 development,
  0.194 held-out).
- Never tune the tool on the held-out numbers; use them only to judge a change.
