---
description: Read-on-demand only (no auto-attach trigger). Closed record of the inline-edit trial for chunks under 5 files (2026-10-27 to 2026-11-23). It covers the routing change, how `bin/lib/opus-trial-cost.jq` measured it, the limits, the review command, and the 2026-12-13 outcome that restored delegation. work-triage-detail.md links here.
last_verified: 2026-12-13
paths: ".claude/rules/work-triage-inline-trial.md"
---

# Work Triage: Inline-Edit Trial

Read-on-demand companion to `work-triage.md` § Execution routing and `work-triage-detail.md` § Inline vs. delegated.

## The trial

**Inline-edit trial to 2026-11-23 (closed).** During the trial, a design-resolved, machine-verifiable chunk under 5 distinct files was edited inline by Opus (`work-triage.md` § Execution routing). The recipe writer makes the edits, can revise mid-turn, and skips the 17-23K token spawn and the lossy handoff summary. The cost is review independence, partly restored because the Sonnet review agents are a different model from the editor.

For a chunk of 5 or more files, the entangled and trivial criteria in `work-triage-detail.md` § Inline vs. delegated still decide whether Opus stays inline.

## Measurement

`bin/lib/opus-trial-cost.jq` sums the `cost` field of `bin/lib/automouse-pricer --index` per worktree transcript dir and reports `n`, median, mean, and p90 for a half-open window `[from, to)`. Under 20 tasks it sets `note: "insufficient-sample"`, the floor in `bin/measure-delegate-cost`. `cost` is recomputed from transcripts and includes subagents, unlike `logged_cost` (`bin/automouse/backfill-costs`). Transcripts age out after 30 days, so the before-window stats were saved to `~/claude-plans/_reports/2026-10-26-opus-inline-trial-baseline.json`. The review compares that file with a fresh run (§ Review).

Known limits:

- **Headless dilution.** Automouse, `/post-plan`, and `bin/plan-now` sessions share the worktree dirs and no index field separates them. They dilute both windows about equally.
- **The headless ledgers cannot see the trial.** `work-triage.md` § Calibration makes this rule a no-op under headless/automouse, so the sidecar `*.costs.jsonl` files price only sessions the trial never changes.
- **Boundary tasks.** A worktree that spans `from` is priced only for sessions on or after it.
- **Observational evidence.** Task mix differs between windows. Treat a median shift as one signal next to redo rate and review findings.

## Review

Due 2026-11-23 and run on 2026-12-13. Baseline: `~/claude-plans/_reports/2026-10-26-opus-inline-trial-baseline.json`. `SPLIT` is `git log --format=%cs -S 'Inline-edit trial' -- .claude/rules/work-triage.md | tail -1`, then run:

```bash
bin/lib/automouse-pricer --index --since SPLIT |
  jq -s --arg from SPLIT --arg to 2026-11-23 -f bin/lib/opus-trial-cost.jq
```

Keep inline if the after median is at or below baseline and both `n` ≥ 20. Otherwise restore delegation. Either way, drop the trial label from `work-triage.md` in the same PR.

## Outcome (2026-12-13)

The review ran on 2026-12-13 with `SPLIT=2026-10-27`:

```bash
bin/lib/automouse-pricer --index --since 2026-10-27 |
  jq -s --arg from 2026-10-27 --arg to 2026-11-23 -f bin/lib/opus-trial-cost.jq
```

After window:

```json
{"from": "2026-10-27", "to": "2026-11-23", "n": 236, "median": 3.8653, "mean": 8.1416, "p90": 17.9453, "note": null}
```

Baseline from `~/claude-plans/_reports/2026-10-26-opus-inline-trial-baseline.json`:

```json
{"from": "2026-09-24", "to": "2026-10-26", "n": 1086, "median": 2.4283, "mean": 5.3247, "p90": 12.6952, "note": null}
```

Both `n` are at least 20. The after median of 3.8653 is above the baseline median of 2.4283, so delegation returned and `work-triage.md` lost the trial label. Opus now stays inline only for an entangled or trivial chunk, at any file count. Transcripts age out after about 30 days. On 2026-12-13 the oldest main-project transcript was dated 2026-11-13, so the after window covers about 2026-11-13 to 2026-11-23. The limits under § Measurement apply too.

## Resident rule text (moved from work-triage.md)

Historical text. It was the resident rule during the trial and no longer applies.

**Inline-edit trial until 2026-11-23.** When both hold and the chunk touches **fewer than 5 distinct files**, Opus edits inline, then runs the chunk's check itself. At 5 or more files, **hand off by default**, without pausing for permission, and spawn **one** Sonnet sub-agent (format: `.claude/skills/plan/_architect-contract.md` § Delegation packets for verbose phases). State the routing call in one line either way. Design and final diff review stay on Opus.

**Trial review due 2026-11-23.** Command, keep-or-restore criteria, and limits: `work-triage-inline-trial.md` § Review.
