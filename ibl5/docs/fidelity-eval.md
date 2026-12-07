---
description: How to score the plan-fidelity reviewer seat offline, with the eval commands, the score line, and the recorded baseline.
last_verified: 2026-12-07
---

# Plan-fidelity eval

The eval replays the post-plan plan-fidelity reviewer over past PRs and reports whether it catches a missing planned file. Decision record: `ibl5/docs/decisions/0320-fidelity-eval-corpus.md`.

## What it scores

The corpus lives in `tools/postplan-harness/fixtures/fidelity-eval/corpus.json`. Each PR gives two cases.

- `pr<N>-clean` replays the merged diff. READY and READY WITH NOTES count as passed.
- `pr<N>-omit` replays the diff with one planned file left out. NOT READY counts as caught.

The eval scores only the verdict word. The log line also shows `names_omit`, which says whether a blocking finding named the missing file.

## Commands

Run each from `tools/postplan-harness`.

| Command | What it does | Spends tokens |
|---|---|---|
| `python3 -m harness.fidelity_eval validate` | Checks the corpus schema and screens the snapshots. | No |
| `python3 -m harness.fidelity_eval smoke` | Runs a two-case fake-model check end to end. | No |
| `python3 -m harness.fidelity_eval run --case pr<N>-clean` | Replays the named cases through the live seat. Takes a comma list. | Yes |
| `python3 -m harness.fidelity_eval run --base origin/master` | Replays with the reviewer surface files read from a ref. | Yes |
| `python3 -m harness.fidelity_eval run --cached-only` | Scores from the cache. A missing case counts as degraded. | No |
| `python3 -m harness.fidelity_eval compare before.txt after.txt` | Exits 1 when the second score is worse and 2 when the lines cannot be compared. | No |
| `python3 -m harness.fidelity_eval mine --write` | Rebuilds the corpus from saved review packets. Reads GitHub. | No |

`run` without `--case` replays every case, one Opus review each. `--out FILE` writes the score line to a file. `surface` prints the surface hash.

To score a change to the reviewer, run the same cases with `--base origin/master --out before.txt`, then without `--base` and with `--out after.txt`, and pass both files to `compare`. `--base` swaps only the surface files the reviewer reads. A change to the Python in `fidelity.py` needs the before run from a checkout of the old code.

## Reading the score line

A run ends with one line of this shape: `fidelity-eval v=<12 hex> c=<12 hex> caught=<a>/<b> passed=<c>/<d> degraded=<e>`.

- `v` is the surface hash. It covers `fidelity.py`, the agent definition, and the procedure docs.
- `c` is the digest of the cases scored. `compare` refuses two lines with different `c`.
- `caught` counts omit cases that got NOT READY.
- `passed` counts clean cases that got READY or READY WITH NOTES.
- `degraded` counts runs with no verdict. They enter neither rate.

## Baseline

fidelity-eval v=adcf3ee4d64c c=343f25b97ffc caught=1/1 passed=1/1 degraded=0

Recorded 2026-12-07 on 2 cases (pr4198 pair).
