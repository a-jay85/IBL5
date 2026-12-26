---
description: bin/check-rules-byte-budget now fails when the reset-ready skill file passes 28,000 bytes, and bin/test-check-rules-byte-budget tests that check.
last_verified: 2026-12-26
---
> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0377: Enforce the reset-ready skill's byte cap in the rules budget gate

**Status:** Accepted
**Date:** 2026-12-25
**Deciders:** post-plan harness (auto-draft)

## Context

`.claude/skills/reset-ready/SKILL.md` tells its editors to keep the file under 28,000 bytes and to cut an old line before adding one. No check read that instruction, and the file grew past the cap. `bin/check-rules-byte-budget` already caps file sizes in CI, but it measured only the files in `.claude/rules/`.

`bin/adr-check` flagged `bin/test-check-rules-byte-budget` as a new `bin/` script of at least 50 lines. That script tests the check described here.

## Decision

`bin/check-rules-byte-budget` gets a fifth check. Its `CAPPED_FILES` list holds one `path|cap` row for each capped file outside `.claude/rules/`. The only row today sets 28,000 bytes for `.claude/skills/reset-ready/SKILL.md`. A file over its cap fails the gate, and the message gives the size, the cap and the overage. It tells the editor to cut old or duplicated wording and leave the cap alone. The check skips a listed file that does not exist, so test fixtures can leave it out.

`bin/pre-commit-hook` and the post-plan stop message name the kind of file to trim: the skill, a rule, or both. The harness lets its fixers shrink a rule only when a rule is over its cap.

This PR also cuts duplicated wording from the skill to bring it back under the cap. `bin/test-check-rules-byte-budget` runs the real gate in a throwaway git repo. It covers a missing file, a file of exactly 28,000 bytes and a file of 28,001 bytes. `.github/workflows/harness-legs.txt` runs the test in CI.

## Alternatives Considered

- **Keep the cap as an instruction in the skill.** Rejected because: the instruction was already there and the file still went over.
- **Write a separate gate for skill sizes.** Rejected because: `.claude/rules/meta-tooling-bar.md` says to extend an existing gate by default, and this one already measures bytes and runs in CI. ADR-0130 kept its check on repeated skill arguments out of this gate because that check has a different trigger. This cap has the same trigger, bytes on disk.
- **Cap every skill file.** Rejected because: only this skill states a cap of its own. A shared number would need a survey of the other skills first.
- **Raise the cap to fit the file.** Rejected because: the file held duplicated wording that could go, and a cap that moves with the file limits nothing.

## Consequences

- Positive: a PR that pushes the skill over 28,000 bytes fails CI.
- Positive: capping another file in CI takes one new row in `CAPPED_FILES`. The commit hook's path pattern and the gate's `--help` text name the file too, so they need the same edit.
- Negative: anyone adding to the skill near the cap must cut something in the same change.
- Negative: the gate's name still says rules, although it now measures a skill file too.
- Negative: the check skips a missing file, so renaming or moving the skill turns the cap off with no failure until someone updates the row.
- Negative: the number lives in both the skill text and the script, and nothing checks that they agree.

## References

- `bin/check-rules-byte-budget`: the gate and its `CAPPED_FILES` list.
- `bin/test-check-rules-byte-budget`: the test for the new check.
- `bin/lib/harness.sh`: the shared test helpers.
- `.claude/skills/reset-ready/SKILL.md`: the capped file.
- `.claude/skills/reset-ready/CHANGELOG.md`: records the cut.
- `.claude/rules/meta-tooling-bar.md`: the rule to extend a gate before adding one.
- `.github/workflows/tests.yml`: runs the gate in CI.
- `.github/workflows/harness-legs.txt`: runs the test in CI.
- `ibl5/docs/decisions/0130-skill-arguments-quoted-once.md`: the earlier choice to keep a different skill check out of this gate.
