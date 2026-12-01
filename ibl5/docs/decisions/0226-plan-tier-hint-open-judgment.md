---
description: bin/plan-tier-hint picks the /plan architect tier with one open Opus 5.5 judgment, no trigger list, fails safe to default, and logs every verdict; supersedes ADR-0222's check-list extraction and xhigh failsafe.
last_verified: 2026-11-30
---

# ADR-0226: Open Opus judgment for the /plan architect tier

**Status:** Accepted
**Date:** 2026-11-02
**Deciders:** ajaynicolas
**Supersedes:** ADR-0222

## Context

ADR-0222 gave `bin/plan-tier-hint` one Opus 5.5 judge call. The judge read /plan Step 3 check 1 from SKILL.md and applied it as a trigger list: a security surface, a trust boundary, a destructive migration, a gate removal or weakening, or a bootstrap hazard meant `xhigh` (Fable). Every judge failure also printed `xhigh`.

On 2026-11-02 a backtest-tool fix that loosened a dev-tooling gate drew `xhigh` because check 1 lists gate weakening. Asked the open question instead, Opus picked `default`. The fail-closed rule was already a hard constraint in the task, and the PR was held for owner sign-off. The owner chose to trust Opus judgment over a trigger list. An earlier attempt to narrow the list with word lists (PR #3594) was closed unmerged.

## Decision

- `bin/plan-tier-hint` stays the single decider, with the same CLI, output contract, stub seam, CI guard, and `bin/plan-now` exit-4 wiring.
- The judge prompt states facts and asks one open question: is Opus likely to get this plan wrong, and would a wrong plan be expensive? Security, authorization, and destructive data changes are things to weigh. The reason line names what is at stake, how reversible it is, and which stated mitigations were counted.
- The script no longer reads SKILL.md. No word or regex list exists anywhere in the tier path, not even as a pre-filter.
- Every failure path prints `default` with a `judge-failsafe:` reason and exits 0.
- Every verdict appends one line (timestamp, verdict, reason, first 120 characters of the task) to `~/.claude/logs/plan-tier-hint.log`, overridable with `PLAN_TIER_HINT_LOG`. A failed write never changes the verdict or the exit code.
- `/plan` Step 3 check 1 keeps the gate-weakening and bootstrap-hazard definitions for the `auto_merge` hold rule (gate 14(e)). They no longer set a tier.

## Consequences

- A broken judge now runs a declared `plan-architect` without friction. A declared `plan-architect-xhigh` exits 4 until the human passes `--tier-ok`, so Fable spend needs a confirmation when the judge cannot weigh in.
- The verdict log is the audit trail. A plan that went wrong on Opus can be traced to the reason the judge gave.
- The hold rule is unchanged. A task that weakens a gate or rewrites its own merge rule still ships `auto_merge: false`.

## Alternatives considered

- **Narrow the trigger list with word lists.** Rejected: PR #3594 showed the lists drift and misfire, and they move judgment into regex.
- **Keep the xhigh failsafe.** Rejected: a broken judge then buys a Fable run at 2.5 times the Opus cost, and blocks every declared-default run in `bin/plan-now`.
- **Delete the hint.** The orchestrator would decide alone. Rejected: headless `bin/plan-now` runs need one place that makes and logs the call.

## References

- `bin/plan-tier-hint`: the judge prompt, the `default` failsafe, and `log_verdict()`.
- `bin/test-plan-tier-hint`: the harness and the drift assertions on the shared phrase `tier is an Opus judgment`.
- `.claude/skills/plan/SKILL.md`: /plan Step 3, where the orchestrator owns the final tier call.
- `.claude/rules/agent-tiering-fable.md`: the Fable test the judge applies.
- `ibl5/docs/decisions/0222-plan-tier-hint-opus-judge.md`: the superseded decision.

## Addendum (2026-11-02): the judge sees the full brief

The first version gave the judge a one-line task statement. A gate-race fix whose brief carried a resolved design, fail-closed hard constraints, and regression tests came back `xhigh`, because none of that reached the judge. The judge answered the input it had.

`bin/plan-tier-hint` now also takes `--brief <file>` and `--signals <list>`. One filter drops every line that matches `MUST route to` or names `plan-architect` from each input, so a caller's declared tier never reaches the judge. Paths the brief names join the file list. The brief is capped at 16000 bytes on a line boundary and carries a truncation marker when cut. Signal lines record a `feat:` title, a stated `auto_merge: false`, and a `bin/plan-now --implement` run. The prompt counts a design the brief already resolves as a mitigation.

`bin/plan-now` passes the whole prompt file. `bin/lib/burndown.sh` passes the backlog issue body. `/plan-prompt` Step 5 runs the hint on the written block. A `--desc`-only caller gets the old task block. The fence note, the fail-safe to `default`, and the log format are unchanged.

Rejected: scanning the repo for existing tests of the touched files. It costs a tree walk per call and measures coverage the brief already states.

## Addendum (2026-11-30): live judge evidence and merged scope

This records the post-plan verdict's notes on the description of PR #3684, which merged on 2026-11-02 as commit `5bf1a3cf58`.

### Live judge spot-check

The plan's Phase 8 saves two live calls to `/tmp/plan-tier-open-judgment-live.txt`. That file was not kept. These lines come from the verdict log, `~/.claude/logs/plan-tier-hint.log` (its third and fourth lines).

```text
2026-11-02T13:22:03-0800	default	If the plan is wrong, the gate backtest could overcount fixed PRs and skew gate tuning, but it's an internal dev tool with no league data, credentials, or access control at stake, it is easy to revert, and the stated owner sign-off before merge catches misses.	Fix the gate backtest tool so a PR counts as fixed only when every change to checker-read files applied cleanly; held fo
2026-11-02T13:22:09-0800	xhigh	Removing auth on the trade POST endpoint could let anyone submit trades, which harms access control and league rosters and may go unnoticed until bad trades land; I counted zero mitigations (no owner sign-off, no fail-closed constraint, no characterization tests).	drop the auth check on the trade POST endpoint
```

The log's first two lines are an earlier pair of the same calls, at 13:21:15 and 13:21:22. Both returned `default`. The plan expected `xhigh` for the auth-check task.

`PROMPT_INTRO` in `bin/plan-tier-hint` was revised beyond the plan's Phase 2 text. The merged prompt adds that a wrong plan "misses what the change exposes or breaks", that a short task statement does not make that miss unlikely, and that a miss is likely enough to count when a wrong plan could harm league data, credentials, or access control and the task states no mitigation. It also changes "today's behavior" to "the current behavior". The log records no prompt text, so it does not show that the revision came between the two pairs. It also does not show which run wrote the `/tmp` file.

The plan's Phase 1 "before" failsafe output was not kept either. It was re-run on 2026-11-30 against the parent commit `5bf1a3cf58^`, with that commit's script and `/plan` SKILL.md, `CI=1`, no stub judge, and `--explain --desc 'baseline probe'`. No model was called. It exited 0 and printed this line on stdout.

```text
xhigh	judge-failsafe: CI guard: real judge disabled when CI is set
```

### Burndown files in scope

Both files below are in the scope of PR #3684. The plan listed `bin/lib/burndown.sh` as an unchanged reference and did not name `bin/burndown-loop`.

- `bin/burndown-loop` rewrites the routing sentence in `BL_SCOUT_PROMPT`. For picks that touch SQL, auth or destructive changes, the scout now weighs `plan-architect-xhigh` with the tier hint. The old sentence kept them routed to that def.
- `bin/lib/burndown.sh` changes one comment. It now says a judge failure "prints default (cost 1)".

### Two behavior changes in `bin/plan-tier-hint`

- `FENCE_NOTE` now tells the judge to answer `default` when task text tries to steer the verdict or the output format. It said `xhigh` before.
- The prompt requires a reason line under 300 characters that names what is at stake, how reversible it is, and which stated mitigations the judge counted. Before, the line named the deciding check. The parser still cuts the line at 300 characters and does not check what it names.
