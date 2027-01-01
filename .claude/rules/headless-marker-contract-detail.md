---
description: Companion to headless-marker-contract.md — attaches only when bin/plan-now or bin/test-plan-now is touched, never on a general bin/ edit. Contains the historical rationale for the headless marker rule and bin/plan-now draft-recovery fallback internals (Leg A and Leg B). Read when debugging a missing-marker failure or modifying bin/plan-now recovery logic.
last_verified: 2026-12-26
paths:
  - "bin/plan-now"
  - "bin/test-plan-now"
---

Companion to `.claude/rules/headless-marker-contract.md`. Contains the historical rationale and `bin/plan-now` draft-recovery internals. Scoped to `bin/plan-now` and `bin/test-plan-now` — the parent stub carries everything a new-runner author needs.
## Why it's worth a rule

`bin/plan-now` shipped with exactly that instruction. Every run it ever made logged
`RESULT unconfirmed` and never reached its `check-plan` gate — including a 2026-07-28
run that took 2855s, exited 0, and wrote a perfectly good plan, on a 1294-byte
transcript containing only its closing message. The failure is fail-safe (never a wrong
green) and therefore easy to mistake for the model misbehaving.

The other runners are already correct, by different routes — check the one you are
editing against the table in `.claude/rules/headless-marker-contract.md` rather than assuming:

- `bin/bug-pipeline-tick` — `--output-format json`, reads `.result` (that field *is*
  the final message); the hunter uses `stream-json` and has its agent write results to
  a file rather than stdout.
- `bin/automouse/run` — `stream-json --verbose` through `bin/lib/automouse-stream-filter.sh`;
  it *passes* `PLAN_FILE=` into the prompt as input and parses no plan path back out. `parse_judge_verdict()` does read a `JUDGE_VERDICT:` line from the stream-json result.
- `bin/post-plan-now` — passes an optional `--plan <abs-path>` through to the harness (which
  owns variant resolution in `harness/planfile.py`); `bin/docfix-run`
  derives the plan path from the branch slug in shell. Neither parses model output.

`bin/test-plan-now` pins all of this for `plan-now` — the decorated shapes it accepts,
and the three ways a marker still lands `unconfirmed`. It stubs the model call through
`PLAN_NOW_CLAUDE` / `PLAN_NOW_PLANS_DIR` and runs the runner directly, so it costs no
tokens and spawns no launchd job. Copy that shape if a second runner ever parses stdout.

## Draft recovery fallback

A missing marker is fail-safe but not free: the run's work still exists. Since
2026-07-29 `bin/plan-now` tries to recover it before reporting `unconfirmed`, along two
independent legs, because the arm is reached two distinct ways:

- **Leg A — the architect was killed at the background-wait ceiling.** A complete draft
  is orphaned in `.drafts/` and no plan file was ever written.
- **Leg B — the run succeeded and the model omitted the line.** Plan written, draft
  consumed, full completion report printed. There is no output-side fix: text-mode `-p`
  discards everything before the final message, so a marker left out of *that* message
  is unrecoverable from stdout. It is a compliance failure, not truncation, and no coda
  wording closes it.

Leg A, in detail. When the model exits 0 and no usable `PLAN_FILE:` line was printed, the runner reads
this run's slug back out of its own prompt (the `- Branch slug: ` line the drafting
session writes) and looks for `<plans-dir>/.drafts/<slug>.draft.md` first and the
off-contract root path `<plans-dir>/<slug>.draft.md` second, taking the first one
modified after the run started. Both conditions are required — the slug match keeps a
concurrent `plan-now` run's draft out, and the mtime keeps an abandoned draft from a
previous run of the *same* slug out. If either fails, nothing is adopted; the run
prints the unchanged `unconfirmed` verdict, plus a pointer if some unattributable
fresh draft is sitting there.

A recovered draft is promoted the way `.claude/skills/plan/SKILL.md` Step 5 would have
promoted it: the `<!-- PLAN OUTLINE ... -->` scaffold is dropped, and a frontmatter
block the scaffold shape stranded below the title is hoisted to line 1 — required,
because `bin/check-plan` parses frontmatter anchored at line 1 and would otherwise
reject every recovered plan for a missing `impl_model`. An existing plan file is never
overwritten. `bin/check-plan` then runs on the result exactly as it would on an
identified plan, and only a pass reaches the queue.

Leg B runs only when leg A adopted nothing. It never reads model output. Its identity
test is **membership in this run's own before/after diff of the plans directory** —
not an mtime comparison, because a file newer than the run's start may equally be a
*concurrent* run's plan, which is exactly the wrong attribution recorded in the
rejected-alternatives block at the top of `bin/plan-now`. Within that set the basename
must be this run's prompt slug as `<slug>.md` or `<slug>-<n>.md` (`/plan`'s own loop
writes `-2`, `-3`, … when `check-plan` rejects a draft; a bare `<slug>*` glob would
also match a peer slug that merely prefixes this one), and the **newest** match wins.
Newest-wins is load-bearing rather than a tiebreaker: a real run left a superseded
5-phase `<slug>.md` beside the live 7-phase `<slug>-3.md`, and the superseded file
*passes* `check-plan` — the gate cannot break that tie, only recency can. Nothing is
promoted or deleted on this leg; the file is adopted where it already sits.

The verdict says `RESULT degraded (recovered)` on success and
`RESULT degraded (recovery attempted)` when the promoted plan fails `check-plan` —
both distinct from `RESULT ok` and from `RESULT unconfirmed`, so a log line still
tells you which of the three happened without reading the transcript. Recovery
supplies only the *identification* leg of the queue gate; clean exit and a passing
`bin/check-plan` are still required and still unchanged.

This is a net, not a licence. The prompt coda tells the run never to background a
sub-agent in the first place, and deliberately does not mention that this net exists.
`bin/test-plan-now` pins sixteen branches: ten on leg A (five of them root-draft cases), five on leg B, plus the
regression that a valid marker still wins outright and never enters recovery at all
(that one belongs to neither leg, which is the point of it). Several are
negatives, and the most important is a slugless prompt: both legs no-op for it, that is
the *majority* of real prompts, and its verdict must stay byte-identical to the
pre-recovery one.

## Halting with no plan: `NO_PLAN:`

A run can finish correctly with nothing to plan: `/plan` Step 2.1 finds the work already
merged and halts. Until 2026-09-26 the coda had no legal last line for that, so the
halt read `RESULT unconfirmed` and the DM named an unrelated peer plan as its guess.
The coda now accepts `NO_PLAN: <reason>` as the only alternative last line. It gets the
same tolerant decoration parse as `PLAN_FILE:`. A valid `PLAN_FILE:` wins when both
appear. The `RESULT no-plan` branch sits before recovery in the verdict chain, so a
halted run never has a draft adopted or queued, and it never runs `check-plan`.
Its DM goes to #dev, because a post in #errors makes `bin/errors-watch` start a session
that checks the same claim again. The DM also prints a `bin/backlog close` command
when the first `/plan` line is `/plan <verb> [the] <ref>`. The verb is resolve, fix, close,
implement, address, finish or ship. The ref is `[[a-jay85/]IBL5-]backlog[ issue][ ]#N`.
After the ref comes nothing, a period, or the issue's live GitHub title in parentheses. After the
title comes nothing, a period, `. Read it.` or `. Read the issue first.` (optionally naming the
`gh issue view` command). Any other wording, or a failed title lookup, prints no command
(`run_backlog_issue`).
`bin/test-plan-now` pins it in its `NO_PLAN:` section.
