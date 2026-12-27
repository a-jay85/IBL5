---
description: "The private jsb-native repo runs its parity loop tests as a CI job. Post-plan holds an IBL5 PR with jsb-native work until the commit its plan names passed that job."
last_verified: 2026-12-26
---

# ADR-0357: jsb-native tests before merge

**Status:** Accepted
**Date:** 2026-12-16

## Context

Some IBL5 plans do their real work in the private jsb-native repo. The IBL5 PR then holds only docs. No check on a docs PR looks at jsb-native, so PRs #4834 and #4839 shipped jsb-native work that no test run gated. The jsb-native repo had no test job at all. The slim reviewer also reported each jsb-native proof test as missing, because it can never appear in the IBL5 diff.

## Decision

The jsb-native repo runs a `parity-tests` job on its own runner for every branch push and for main. The job fails on a failed test, and on any skip or expected failure that a committed allowlist does not name with a reason.

A plan with jsb-native work names the main commit under `## Outcome`:

```
**jsb-native commit:** <40-hex main sha>
```

Post-plan checks that commit in `tools/postplan-harness/harness/jsb_proof.py`. It clears the PR only in state `pass`. That needs all of these:

- The commit is on jsb-native main.
- The newest `parity-tests` run on exactly that commit finished and succeeded.
- The proof test the plan names exists there, is not on the skip allowlist, and sits in a file that commit changed.

Every other answer holds the PR, including a GitHub error or a missing checkout. The states are `no-marker`, `malformed-marker`, `proof-unparsed`, `could-not-run`, `not-on-main`, `missing-job`, `pending`, `failed`, `proof-missing`, `proof-ambiguous`, `pre-gate`, `skipped` and `stale`. A PR with no jsb-native work gets `none` and nothing changes for it.

A hold adds one important finding to the slim review record after the reviewer has replied. The PR stays unarmed, and the required status shows `REVIEW-HOLD:`.

## Alternatives Considered

- **A new arming condition in post-plan**. Rejected because: the slim review hold already keeps the PR unarmed and the required status pending, so a second hold adds nothing.
- **Read skips from the job log**. Rejected because: logs can hold private data, and IBL5 is public.
- **Compare commit dates to catch an old commit**. Rejected because: a date does not say whether that commit changed the proof test.
- **Register the runner again on each restart**. Rejected because: that changes the runner id and drops the registration.

## Consequences

- Positive: an IBL5 PR whose plan shows jsb-native work cannot arm when that work failed, skipped or never ran its proof test.
- Positive: IBL5 publishes only the commit, the job name, the state and the proof test name.
- Positive: a runner restart keeps the same registration, and `start.sh --rollback` in jsb-native brings back the previous image.
- Negative: the parity loop still pushes jsb-native main directly. A red job there does not pause it.
- Negative: the check sees only what the plan says. A plan that leaves out the commit line and marks an edited jsb-native file as reference only gets `none`. The plan contract requires the line for that reason.
- Negative: a commit older than the skip gate always holds as `pre-gate`. Its green run could hide a skip.
- Negative: when the job was pending or red, someone must fire post-plan again after it turns green.

## References

- `tools/postplan-harness/harness/jsb_proof.py`
- `tools/postplan-harness/tests/test_jsb_proof.py`
- `.claude/agents/pr-slim-reviewer.md`
- `.claude/rules/workflow-continuity-detail.md`

## Addendum: unmerged jsb-native commits hold an automouse plan (backlog#2783)

Before `bin/automouse/prompt-impl` files a plan as done, it runs `bin/jsb-native-wt --check-merged <ibl5-worktree>`. The command exits 1 when the nested checkout holds uncommitted files or commits that jsb-native `origin/main` lacks, or when git cannot tell. It judges the jsb-native branch named after the worktree as well, because the nested checkout can be detached, on another branch or gone. With no worktree left, `--check-branch <slug>` judges that branch alone. The plan then goes to `skipped/` with a report that names the branch and commits. Those stay in the main jsb-native repo even if the runner removes the empty IBL5 worktree. A squash-merged branch passes when `origin/main` still holds its content, or when one commit there has exactly the same patch. The patch test is skipped when merging the branch would cleanly change `origin/main`, for example because main later deleted a file the squash added. The plan is held then, and also when no commit there has the same patch. A person then decides. The merged sweep in `bin/automouse/self-heal` runs the same check on every branch the plan claimed, so it cannot move a held plan to `done/`. The `depends_on:` gate in `bin/lib/plan-depends-on` runs it too, so a plan that depends on a held one keeps waiting.
