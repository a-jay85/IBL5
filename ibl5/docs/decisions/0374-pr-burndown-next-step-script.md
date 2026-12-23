---
description: A read-only script picks the next step for a stuck PR in /pr-burndown, and every loop in it ends on an unchanged change.
last_verified: 2026-12-23
---

# ADR-0374: Pick the next step for a stuck PR in a tested script

**Status:** Accepted
**Date:** 2026-12-22

## Context

`/pr-burndown` decides after each fix job whether to launch another one, fire post-plan again, wait, or ask the owner. That choice has twelve inputs. The skill held it as tables and prose, and no test walked the cases. Six review rounds on one PR each found one more state the prose missed. The last one was a re-fire with no stop: a run whose slim review never completes exits 0 and posts no failure comment, so the count of failure comments stayed at zero.

## Decision

`bin/pr-next-step` reads one PR live and prints one step with its reason. It never fires, launches, arms, labels or comments. The skill runs it and does what it prints. One pure function, `resolve`, takes every fact and hands it to the rules, so a fact that stops a fire also stops an arm and a waiter. The rule for the step, `decide`, is pure too, and `bin/test-pr-next-step` walks every combination of its inputs. A second table in that test crosses the raw facts through `resolve`, each row in two input orders. A fact the script cannot read, or a value it does not know, gives `unread`, which never launches or fires.

- **Judgment stays with the caller.** Whether a comment asks to hold the merge, whether an owner decision is open, and what stopped a job come in as arguments. A missing one counts as not clean.
- **History lives in the PR's comments.** Fix rounds, failures, fires and questions are read from OWNER comments, so a cleared `/tmp` resets nothing. The harness posts `<!-- slim-review-incomplete: v1 head=<sha> -->` when a run ends with exit 0 and an incomplete review. `bin/pr-refire-after-job --launch` posts the round comment before the job starts, and the `run:` command posts the fire comment after the fire worked. A job that dies at startup still counts as a round, and a fire that `bin/post-plan-now` refused does not count.
- **An owner item stops every merge path.** While an id in `--needs-owner` or an owner decision is open, no fix job may arm and no waiter starts. An owner item, or a problem no round can clear, gives `tell` before the script looks at the verdict. An owner's yes to a re-review does not settle an owner item. On an armed PR the script also prints the command that turns auto-merge off. One function, `finish`, prints every result, so a read that fails halfway still prints that command.
- **A fact counts only for its own change.** Fix rounds, failures, incomplete reviews, fires and questions each name a head, and the script compares that head's change with the live one. A failure on an older change is no problem of this one. The verdict sticky names no head, so its incomplete flag only makes the verdict out of date. The verdict itself counts as out of date when the force-push history shows that the reviewed commit carried another change. A round comment with no head covers only the ids it lists. A head whose change is already on master has an empty diff, and that is another change.
- **Success clears the count.** A round counts only while a problem it was sent for is still there. A conflict is a new problem on each head. A READY verdict clears the failures, incomplete reviews, fires and questions before it.
- **Counts belong to the change.** Two heads with the same `git patch-id` against `origin/master` count as one, because post-plan rebases before it reviews and each rerun has a new SHA.
- **Every loop ends on an unchanged change.** The limits are in the script's `--help`. Fix rounds that change the PR have no limit, as the owner settled on 2026-12-22.

`bin/lib/pr-refire-facts.sh` holds the live reads that this script shares with the waiter, `bin/pr-refire-after-job`.

## Alternatives Considered

- **Add the missing rows to the skill's tables.** Rejected because: six rounds of that each left a state out, and nothing could test the result.
- **Add a mode to `bin/pr-refire-after-job`.** Rejected because: that script fires post-plan and launches jobs, and a read-only command is easier to prove read-only on its own.
- **Count incomplete reviews per head SHA.** Rejected because: a rerun after a master push has a new SHA, so the count would never reach two.

## Consequences

- Positive: a new state is one test row, and a broken rule turns the test red.
- Positive: the skill no longer holds a second copy of the rules.
- Positive: the commands that launch and fire post the comments that count them, so a dead job or a skipped step cannot hide a round or a fire.
- Negative: for `ask`, `tell` and `stopped`, the caller must post the printed `note:` comment, or the owner is told twice.
- Negative: each incomplete review adds one comment to the PR.

## References

- `bin/pr-next-step`, `bin/test-pr-next-step`
- `bin/lib/pr-refire-facts.sh`, `bin/pr-refire-after-job`
- `tools/postplan-harness/runner.py`, `tools/postplan-harness/tests/test_incomplete_review_note.py`
- `.claude/skills/pr-burndown/SKILL.md`
