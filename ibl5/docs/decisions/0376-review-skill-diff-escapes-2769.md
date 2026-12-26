---
description: The pr-review and security-audit skills fetch diffs that hold terminal escape codes, strip the control bytes, and stop when gh fails. A CI test runs the skills' own code blocks.
last_verified: 2026-12-25
---
> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0376: Fetch PR diffs with escape codes in the review skills and test the skill text

**Status:** Accepted
**Date:** 2026-12-25
**Deciders:** post-plan harness (auto-draft)

## Context

Step 2c of the `pr-review` and `security-audit` skills saves the output of `gh pr diff` in `$DIFF`, and every later step reads that variable. `gh` exits 1 on a diff that holds terminal escape codes unless the caller passes `--allow-escape-sequences`. An older `gh` rejects that flag as unknown. The old blocks never checked whether the fetch worked, so a failed fetch could leave a reviewer with an empty or partial diff.

`bin/adr-check` flagged `bin/test-review-skill-diff-fetch` as a new `bin/` script of at least 50 lines. That script tests the fetch described here.

## Decision

Step 2c in both skills calls `gh pr diff --allow-escape-sequences`. It retries without the flag only when `gh` reports that flag as unknown. On any other failure the block shows the error from `gh`, tells the reviewer to stop, and exits 1.

The block deletes raw control bytes from the diff with `tr`, so none reaches a posted comment. Tab, newline and carriage return stay. It prints the diff with `printf`, because `echo` in zsh turns a literal `\033` into a raw escape byte.

`bin/test-review-skill-diff-fetch` cuts the Step 2c block out of each `SKILL.md` and runs it as written against a stubbed `gh`. It covers an accepted flag, an older `gh`, a failed fetch and a failed retry. It runs each case under bash, and under zsh when zsh is installed. `.github/workflows/harness-legs.txt` runs the test in CI.

## Alternatives Considered

- **Pass the flag with no fallback.** Rejected because: a machine with an older `gh` would then fail on every PR, including PRs with no escape codes.
- **Retry without the flag after any failure.** Rejected because: a retry after an outage or a login error adds a second call and can hide the first error.
- **Keep the control bytes in the diff.** Rejected because: a reviewer can quote a diff line in a comment, and the raw bytes would go with it.
- **Share one fetch script.** A script under `bin/` would remove the second copy of the function. Rejected because: the skills would gain a script dependency and need permission to run it, while the block needs only `gh` and `tr`. The test runs both copies, so a copy that breaks one of the tested cases fails CI.

## Consequences

- Positive: both skills can review a PR whose diff holds escape codes.
- Positive: a failed fetch stops the review with the error from `gh` on screen.
- Positive: the test reads the skill files directly, so an edit that breaks a tested case fails CI.
- Negative: the reviewer cannot see that control bytes were in the diff, because the block removes them without a notice.
- Negative: the two skills each hold a copy of `fetch_pr_diff`, and a fix must go in both.
- Negative: the fallback matches the text of the `gh` error. If `gh` rewords it, an older version without the flag stops the review.
- Negative: the test finds the block by its `### 2c.` heading and bash fence, so renumbering that step means editing the test.
- Negative: the test uses a stub, so it cannot notice a change in the real `gh`. A runner without zsh checks the blocks under bash only.

## References

- `.claude/skills/pr-review/SKILL.md`: Step 2c for the full diff.
- `.claude/skills/security-audit/SKILL.md`: Step 2c for the PHP-only diff.
- `bin/test-review-skill-diff-fetch`: the four cases for each skill and shell.
- `bin/lib/harness.sh`: the shared test helpers.
- `.github/workflows/harness-legs.txt`: runs the test in CI.
