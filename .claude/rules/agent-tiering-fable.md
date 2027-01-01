---
description: Read-on-demand only (no auto-attach trigger) — when Fable is justified over Opus, and how to use it, effort per surface, how the /plan architect tier is judged. Ask the owner before any Fable spawn; state the justification in one line. Parent agent-tiering.md carries the resident one-line summary. Also holds the Haiku 5.5 measurement and price cliff.
last_verified: 2026-12-26
paths: ".claude/rules/agent-tiering-fable.md"
---

Read-on-demand companion to `agent-tiering.md` § Tiers (Fable row).

## When Fable is justified

Default to Opus. Fable 5.2 costs 2× Opus 5.6 per token ($8/$40 vs $4/$20 per MTok, claude-api skill, checked 2026-12-21), so it must buy something Opus likely can't. Cache reads cost the same on both ($0.20 per MTok). Use Fable when **both** hold:

- **Opus is likely to get it wrong.** The task needs an exhaustive negative proof ("X never happens anywhere"), or a verdict where Opus has a track record of confident wrong answers. For a plan, that means closing every way around a guard, detector, allowlist, or fence. Opus tends to fix the bypasses a task lists and miss the ones it does not list. Opus 5.5 plans security, authorization, migration, gate, reverse-engineering, review, and rule-writing tasks well, so a task of that kind with no bypass hunt stays on Opus.
- **A wrong answer is expensive.** It would ship, land in an ADR or backlog, or need a redo loop (revert, regen goldens, rebaseline tests) that costs more than the 2×. For a plan, a missed bypass must pass silently on a guard that protects what merges to master, access control, credentials, or league data. A stated owner sign-off before merge keeps the plan on Opus.

If Opus stalled at medium effort, rerun it at high first. On the 2026-10 review-seat run one Opus 5.5 high call cost $0.36 (one toolless review seat). The 30-day ledger mean to 2026-10-25 is $0.79 per Opus 5.5 call at session-default effort. Both sit well under a Fable rerun at 2× the per-token price.

If Opus at high still falls short, move to Fable at high. Do not raise Opus to `xhigh` or `max` first. Anthropic's model-choice guide (claude.dev, "Which Claude model should you build with") reports Fable 5.2 at `high` matching Opus 5.5 at `max` on FrontierCode 2.0 for about half the cost per task. We have not checked that comparison against Opus 5.6.

When the test passes, ask the owner before you spawn Fable. Name the task in one line and say which trait makes Opus risky. A headless run cannot ask, so it stays on Opus unless the owner launched it with `bin/plan-now --tier-ok` on a Fable brief (`/plan` Step 3). Once the owner says yes, spawn with `model: "fable"`. Claude cannot switch its own session model, so Fable work is always a sub-agent.

When the test fails, stay on Opus (or a lower tier). Most tasks fail it.

## Effort

`high` on every surface that takes the flag. `max` vs `high` is unmeasured. On the 2026-10 review-seat run (§ Review-seat measurement table below) the Opus max cell hit the time cap after 3 calls, one of them a 280 s timeout. Opus high was conclusive: H 0.33, $0.356 per call, 47.6 s per call.

Every measurement in this file ran on Opus 5.5, Sonnet 5.5 or Fable 5.1. Opus 5.6 and Sonnet 5.6 are unmeasured here. Anthropic's effort page (read 2026-12-21) says to start both 5.6 models at `medium` and then test other levels, because each level is calibrated differently from 5.5. The `high` pins stay until a run on 5.6 shows that `medium` loses nothing.

- `bin/pr-review-now`: `EFFORT=high`, passed as `--effort`.
- `bin/plan-now`: `--effort high` on the orchestrator.
- `bin/post-plan-now`: no `--effort`. [PR #4241](https://github.com/a-jay85/IBL5/pull/4241) retired the Sonnet 5.5 skill engine, so there is nothing left to compare.
- The three architect defs: `effort: high` frontmatter.
- The post-plan slim review seat: the harness spawns it with `--agent pr-slim-reviewer` and passes no `--effort`, so the seat gets the CLI default for its model. That default was `medium` on Opus 5.5, where the captures below ran. It is unconfirmed on Opus 5.6. On 5.5 the user `effortLevel` in `~/.claude/settings.json` did not change it, and the `effort: high` frontmatter in `.claude/agents/pr-slim-reviewer.md` had no effect on this path. Both behaviours are unconfirmed on 5.6. Stub-server captures on CLI 2.1.346 (review of PR #4791) showed `output_config.effort: "medium"` on that argv with `effortLevel` set to `low`, `high` and `xhigh`. The value changed only with `--effort high`, `--settings '{"effortLevel":"low"}'` or `CLAUDE_CODE_EFFORT_LEVEL=low`. Without `--agent`, Opus 5.5 and Sonnet 5.5 also ignored `low` and `high` in the file, while Opus 4.6 followed it. These were API-key runs; an OAuth login was not tested.
- Other post-plan harness model calls: no flag. They take the CLI default for their model. That default is unconfirmed for Opus 5.6 and Sonnet 5.6. The captures ran on the 5.5 models and did not check these calls one by one. The 2026-11-04 run on the 5.5 models found no loss from `medium` on agent A (§ Medium vs high below).

The measurement covers one toolless code-review seat. Planning surfaces (`bin/plan-now`, the architect defs) stay at `high` by judgment, because no planning corpus exists.

Re-tune trigger: a new measurement in which `opus-max` beats `opus-high` under the real-gap test justifies `max` for review seats. A tie keeps `high`.

## Review-seat measurement table

These cells measure one toolless review seat (agent A) on the 8-case code-review subset, at explicit `--effort`. The `fable-high` cell ran Fable 5.1. Fable 5.2 has not been measured here. The production slim seat is a different seat, with tools, at the CLI default (`medium` on Opus 5.5, unconfirmed on 5.6), so no cell in this 2026-10 table equals current production behavior. § Medium vs high below has the `medium` cells. Agents B and D, the security seat and the verifier seats were not measured.

- **R1.** Sonnet high tied Opus high on review (H 0.42 vs 0.33, S 2/6 each) at 2.1× lower cost per call.
- **R6.** Opus 5.5 is 2.0× Sonnet 5.5 per token (claude-api skill); `bin/measure-delegate-cost` measures about 1.63 to 1.7× effective; agent A measured 2.1× per call.

| cell | model | effort | bug runs | H | S | spread | FP | C (USD/call) | T (s/call) | verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| sonnet-high | claude-sonnet-5-5 | high | 12 | 0.42 (5/12) | 2/6 | 0.17 | 0 | 0.168 | 30.6 | ok |
| opus-high | claude-opus-5-5 | high | 12 | 0.33 (4/12) | 2/6 | 0.00 | 0 | 0.356 | 47.6 | ok |
| opus-max | claude-opus-5-5 | max | 2 | 0.50 (1/2) | 1/6 | n/a | 0 | 0.659 | 212.0 | inconclusive: 2 completed bug runs < 8; error rate 33% > 25% |
| fable-high | claude-fable-5-1 | high | 5 | 0.40 (2/5) | 2/6 | 0.50 | 0 | 0.940 | 112.2 | inconclusive: 5 completed bug runs < 8; error rate 33% > 25% |

Total spend $19.51 ($19.13 measured plus $0.38 in probes), under the $25.00 ceiling. Each cell ran in its own driver process with its own budget share. Opus max stopped at the time cap after 3 calls. Fable high stopped after 9 calls with 3 errors. Prior data, not re-measured: [#2996](https://github.com/a-jay85/IBL5/pull/2996) (Sonnet 5.5 vs Opus 5.5 negative-proof A/B) and [#2977](https://github.com/a-jay85/IBL5/pull/2977) (Haiku 5.5 retier).

The `harness.tier_measure` module that ran this measurement was deleted by ADR-0328. To re-run it, restore the module from git history first. Its $25 ceiling was a module constant.

## Medium vs high

The 2026-11-04 run measured what production ran then: `sonnet-medium` is the default depth and `opus-medium` is deep depth. Both `high` cells were re-run the same day as controls. Same seat and corpus as the table above.

| cell | model | effort | bug runs | H | S | spread | FP | C (USD/call) | T (s/call) | verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| sonnet-high | claude-sonnet-5-5 | high | 12 | 0.33 (4/12) | 2/6 | 0.00 | 0 | 0.161 | 28.0 | ok |
| sonnet-medium | claude-sonnet-5-5 | medium | 12 | 0.33 (4/12) | 2/6 | 0.00 | 0 | 0.134 | 11.8 | ok |
| opus-high | claude-opus-5-5 | high | 12 | 0.33 (4/12) | 2/6 | 0.00 | 0 | 0.374 | 63.2 | ok |
| opus-medium | claude-opus-5-5 | medium | 12 | 0.50 (6/12) | 3/6 | 0.00 | 0 | 0.333 | 43.1 | ok |

Total spend $14.03. Sonnet `medium` caught the same cases as Sonnet `high`. Opus `medium` caught one more case (`team-page-missing-pick-team`) in both runs. Six bug cases are too few to call `medium` better, so this shows only that `medium` lost nothing here. The `high` pins above are unchanged. Reproduce with `--drop-cell opus-max --drop-cell fable-high`.

## Pinned agent defs

A def whose frontmatter pins `model: fable` always runs on Fable. Today that is `plan-architect-xhigh` at high effort. The `/plan` architect tier is an Opus judgment that `bin/plan-tier-hint` makes with the test above. The orchestrator follows that pick. It may move an xhigh pick down to Opus. It needs the owner's OK to move a pick up to xhigh, so a headless run never does (`/plan` Step 3). A headless run spawns Fable only when `bin/plan-now` set `IBL5_FABLE_OK=1`, which it does for an owner's `--tier-ok` on a brief that names `plan-architect-xhigh`. The Fable gate in `~/.claude/hooks/skill-gate.sh` denies every other headless Fable spawn.

A human may route any task to either architect. When `bin/plan-now` sees a declared tier that disagrees with the hint and one side is xhigh, it exits 4, and `--tier-ok "<reason>"` records the override. Every verdict lands in `~/.claude/logs/plan-tier-hint.log` with its reason, so a tier pick that went wrong can be traced.

The judge reads the `/plan` task line, the full brief with its tier-routing lines removed, and the paths the brief names. Burndown passes the backlog issue body as the brief. A design the brief already resolves counts as a mitigation.

## Asm-level static RE (JSB engine): no default tier

Asm-level static reverse-engineering gets no tier of its own. It takes the same Fable test as any other task. For a `/plan` run, `bin/plan-tier-hint` picks the architect, and the orchestrator keeps its verdict. Do not move an RE plan to `plan-architect-xhigh` when the hint says default. Do not add a Fable verify pass to an Opus RE draft unless the Fable test above passes for that draft. The owner set this on 2026-11-16, after an RE plan ran on Fable over a default hint.

## Haiku 5.5 measurement

A/B on 2026-10-08 (Sonnet twice, Haiku once, bar sealed first): `~/claude-plans/_reports/2026-10-08-haiku-5-5-vs-sonnet-5-5-ab.md`.

| Surface | Tasks | Verdict | $/task S, H |
|---|---|---|---|
| `explore` | 8 | PASS | 0.154, 0.010 |
| `manual_test` | 8 | FAIL | 0.059, 0.003 |
| `fat_tail_digest` | 6 | PASS | 0.082, 0.005 |
| `security_probe` | 5 | PASS (on Haiku) | n/a, 0.007 |
| `backlog_housekeeping` | 0 | NO-LIVE-SURFACE | n/a |
| `agent_d` | 0 | TRIGGER-UNMET | n/a |

Only parity moves a surface. Cost never offsets a quality drop; a refusal fails it. Agent D stays on Sonnet until its trigger holds (20+ examples per category, 4 weeks of precision data).

**Price cliff.** Haiku bills $0.10/$0.50 per MTok to 100K prompt tokens per request (cache included), $0.50/$2.50 above, 1/4 of Sonnet's input rate. A multi-turn agent's prompt grows each turn and can cross 100K late. Send those jobs to Sonnet.
