---
description: A behavior PR carries one outcome line in its plan and PR body. An Opus bot does that outcome on the worktree stack and posts a head-stamped verdict comment. Arming condition (22) holds a behavior PR until the verdict on its current head is Works.
last_verified: 2026-12-15
---

# ADR-0336: Outcome proof before a behavior PR arms

**Status:** Superseded by ADR-0351
**Date:** 2026-12-09

## Context

The owner said: "I don't want to know what got tested, ultimately I want to know that the PR works as intended. If nothing got tested but it works, then great. If everything under the sun got tested, but the PR doesn't do what it should, then the tests were meaningless." Two PRs showed the gap. PR [#4642](https://github.com/a-jay85/IBL5/pull/4642) added a POST endpoint, a cross-table move and an award insert, and its only question for the owner was "Merge if the offseason checklist page looks right to you in the PR screenshot". PR [#4649](https://github.com/a-jay85/IBL5/pull/4649) named a JSB Camp run on the .3 VM in its Decision line, and nobody ran it.

## Decision

`bin/lib/outcome-exempt.txt` (example) is the one list of paths that need no outcome line: docs, tests, tooling (`bin/`, `tools/`, `.claude/`, `.github/`) and the shadow Go engine under `engine/`. A changed path that matches no line is a behavior path, so an unknown path counts as behavior.

A plan whose Critical Files change targets include a behavior path carries `## Outcome` with one `**Outcome:**` line. The line says what a user or the commissioner does and the result they get. `bin/check-plan` gate `[OC]` rejects a missing line, a placeholder, and any line that mentions looks (`looks`, `screenshot`, `appears`, `visually`, `feels`, `seems`). A looks question goes in its own Truly-manual row.

Post-plan copies the line into the PR body between `<!-- outcome-line -->` markers, a span LLM body edits may not touch. After manual testing, an Opus bot reads that span, does the outcome on the worktree stack with `Read` and `curl` only, and posts one sticky comment marked `<!-- outcome-verdict -->`. The comment carries `Works`, `Broken: <reason>` or `Could not check: <reason>`, the 40-hex head the run used, the outcome line and what the bot saw. A later push makes the verdict stale. Only OWNER, MEMBER and COLLABORATOR comments count.

`tools/postplan-harness/harness/outcome_verdict.py` is the one parser. `bin/outcome-verdict` wraps it for shell callers and for the burndown card. It returns `works`, `broken`, `could-not-check`, `stale`, `missing` or `garbled`, and only `works` passes.

Arming condition (22) holds a behavior PR whose state on the current head is anything but `works`. `ghad.pr_merge_auto` refuses on its own, so a harness arm path that skips `evaluate` still holds. `bin/lib/pr-armable.sh` gives `pr-triage --arm` and `text-hold-recheck` the same check.

PR1 runs site outcomes only. A JSB outcome (the line names JSB, jumpshot, sim or the VM) gets `Could not check: no JSB runner yet`, which holds. An outcome that needs JavaScript also gets `Could not check`, because a browser script would run code inside a session that holds the owner's logins.

## Alternatives Considered

- **Required status check.** Rejected because it would also gate the owner's own merges and needs a branch-protection change.
- **Verdict as a PR-body line.** Rejected because LLM body edit rounds rewrite the body, and a comment carries an author association for the trust filter.
- **List of behavior paths.** Rejected because a new directory would pass silently. The exempt list fails closed.
- **Ask the model whether an outcome is JSB.** Rejected because a regex cannot talk itself into a pass.

## Consequences

- Positive: a behavior PR arms only after a bot did the outcome on that exact head and saw it work.
- Negative: behavior PRs with no Works verdict on the current head hold, including ad-hoc PRs and PRs opened before this change. A post-plan rerun posts a verdict.
- Negative: JSB outcomes hold until a VM runner lands.
- Neutral: the owner's explicit merge stays ungated; it is his override.
- Remove `^engine/` from `bin/lib/outcome-exempt.txt` (example) when the Go engine drives anything a user sees.

## References

- `bin/lib/outcome-exempt.txt` (example)
- `bin/outcome-verdict`
- `bin/check-plan`
- `tools/postplan-harness/harness/outcome_verdict.py`

## Addendum: plan-blind PRs (2026-12-09)

The Consequences section says a post-plan rerun posts a verdict for an ad-hoc PR. That held only for plan-driven PRs. A plan-blind PR has no outcome line in its body, so every run posted `Could not check: no outcome line in the PR body`, and a rerun posted the same thing. From ADR-0339 on, a plan-blind run reads the owner's request from the intent file instead, and the bot names the outcome it checked in the verdict comment.

## Addendum 2026-12-14

ADR-0351 retires the outcome bot and arming condition 22. A behavior plan now names its proving test on a `**Proof:**` line under `## Outcome`, and the slim reviewer checks that test.
