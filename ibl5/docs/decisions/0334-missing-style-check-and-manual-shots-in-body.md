---
description: Manual-row hover shots, a CI-owned manual-shots block in the PR body, and bin/check-missing-style for PHP class names with no style rule.
last_verified: 2026-12-09
---

# ADR-0334: Manual-row screenshots in the PR body and a missing-style check

**Status:** Accepted
**Date:** 2026-12-09
**Deciders:** Owner

## Context

On 2026-12-09 the owner went to sign off two UI pull requests and could not see what changed. One PR had no picture at all, because its manual row needed a hover and the row writer took hover as unshootable. PR 4642 had a picture, but only in a sticky comment. That picture showed a page where four `offseason-step-*` classes had no style rule, so the page looked broken and nothing flagged it. The owner reads the PR body. The existing `vr-new-screens` and `vr-agent-shots` blocks cover only new pages and agent shots.

## Decision

Four changes, all aimed at the same sign-off step.

1. A manual-row `vr:` cell may carry a `hover=<selector>` clause. `ibl5/tests/e2e/manual-rows.spec.ts` hovers the element and takes a viewport shot instead of a full-page shot. Gate `[Q]` in `bin/check-plan` rejects a `no-vr:` reason that says hover is the problem. `bin/test-check-plan` covers both rules.
2. CI owns a third PR-body block, `vr-manual-shots`, placed after `## Manual Testing`. `bin/vr-review-comment --update-pr-body-manual=<rows file>` builds it from the gitignored `vr-manual-rows.json` that CI writes in the `ibl5/` directory, through `ibl5/tests/e2e/vr-pr-body.ts` and runs from the `Splice manual-row screenshots into PR body` step in `.github/workflows/e2e-tests.yml`. The step waits for the first screenshot URL to answer, so the per-SHA gallery link is live before the body points at it. It rewrites the link on every run. Zero rows removes the block. The body is outside the `human-approved` fingerprint (`bin/lib/human-signoff-classifier.sh`), so the splice never clears an approval.
3. The post-plan harness copies CI-owned blocks from the live PR body into every body it writes. `carry_ci_blocks` in `tools/postplan-harness/harness/body_edits.py` does this and `pr_edit_body` in `tools/postplan-harness/harness/adapters/ghad.py` calls it. If a block's markers are unbalanced in either body, the outgoing body is written as it is.
4. `bin/check-missing-style --base=<ref>` fails a PR that adds a PHP class name under `ibl5/classes/` with no matching rule in the built stylesheet `ibl5/themes/IBL/style/style.css`. It reads added lines only, skips dynamic names and prefixes built at runtime, and treats a name that a JS or TS file toggles at runtime as styled. A stylesheet with fewer than 50 selectors exits 3 (fail closed), so an unbuilt sheet cannot pass the check. Exit codes: 0 pass, 1 missing, 2 usage, 3 cannot run. CI runs it in the `ibl5-ts-unit` job of `.github/workflows/tests.yml` on pull requests, after a Tailwind build. `bin/test-check-missing-style` runs in the `static-guards` job and in `bin/run-meta-checks-local`.

## Alternatives Considered

- **Extend orphan-css.** `bin/check-orphan-css` already compares classes and styles. Rejected because it checks the other direction (a rule with no user) over the whole tree. This check reads the added lines of one PR and needs the built sheet.
- **Post-plan writes the shots.** Post-plan already owns the body. Rejected because screenshots exist only after CI runs, so only CI can write them.
- **Keep hover rows as `no-vr:`.** Rejected because that left the owner with no picture, the exact gap in the incident.
- **Read Tailwind source.** Rejected because a class can be defined in several source files and through `@apply`. Only the built sheet is what the browser gets.

## Consequences

- Positive: the owner sees the manual-row screenshots in the PR body, including hover states.
- Positive: a PR that ships an unstyled class name fails before sign-off.
- Positive: a post-plan body rewrite keeps the CI blocks.
- Negative: the `ibl5-ts-unit` job builds the stylesheet on pull requests, which adds a Tailwind build to that job.
- Negative: a class styled only by a rule outside the built sheet needs an entry in the sheet or a JS hook, or the check flags it.

## References

- `bin/check-missing-style`
- `bin/test-check-missing-style`
- `bin/vr-review-comment`
- `bin/check-plan`
- `ibl5/tests/e2e/vr-manual-rows.ts`
- `ibl5/tests/e2e/vr-pr-body.ts`
- `tools/postplan-harness/harness/body_edits.py`
- `.github/workflows/e2e-tests.yml`
- `.github/workflows/tests.yml`
- `.claude/rules/visual-review-prs-detail.md`
