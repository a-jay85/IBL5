---
description: A pull_request CI job diffs from HEAD^1, the parent of the merge commit it checked out, and never from github.event.pull_request.base.sha; bin/ diffs from origin/<base> narrow with three-dot or merge-base; bin/check-two-dot-diff-base enforces both.
last_verified: 2026-12-27
---

# ADR-0349: CI PR diffs use the merge commit's parent as the base

**Status:** Accepted
**Date:** 2026-12-13

## Context

Two review findings caught a CI step reading master's newer lines as the PR's own. In #4482, `bin/check-doc-counts` ran with `--since=` the event base (thread 4780712068). In #4249, `BASE_SHA` from the event base fed the parity-rule guard (thread 4705469809). A temp-repo measurement showed why. A `pull_request` job checks out the PR merge commit. When master has moved past the stored `github.event.pull_request.base.sha`, a two-dot diff, a three-dot diff and `merge-base` from that SHA all list master's own files. Only `HEAD^1` lists the PR's files alone. This corrects the backlog issue's wording, which asked for three-dot diffs.

## Decision

In a workflow, a PR job resolves its diff base as `$(git rev-parse HEAD^1)`, and the token `github.event.pull_request.base.sha` is banned outright. In `bin/`, a `git diff` from `origin/<base>` narrows with `...` or `merge-base`. A deliberate use carries the marker `# two-dot-ok: <reason>` (reason of 10 or more characters) on the same line or the line directly above. The workflow rule assumes the job checks out the PR merge commit at the workspace root. The `e2e` job in `.github/workflows/e2e-tests.yml` checks out the PR head branch, so its three-dot diff from the event base is correct and takes the marker. `bin/check-two-dot-diff-base` enforces both rules in the static-guards job of `.github/workflows/tests.yml`, and its harness `bin/test-check-two-dot-diff-base` runs first in the same step.

## Alternatives Considered

- An allowlist of today's 25 sites, fixed later. Rejected because live CI steps would keep reading master's lines as PR lines, and each entry would need its own follow-up issue.
- A merge-base or three-dot rule in workflows. Rejected because the measurement shows neither fixes anything on a merge-commit checkout.
- Tracing the event base through `env:`, step outputs and `$GITHUB_ENV` to a diff call. Rejected because every diff use of the stored base is wrong on a merge-commit checkout, so banning the token is enough, and tracing would need a YAML-plus-shell parser.

## Consequences

- Positive: the 17 live workflow sites now diff from `HEAD^1`, and push-event fallbacks to `github.event.before` stay as they were.
- Positive: `bin/check-rules-byte-budget`, `bin/postplan-fix` and `bin/docfix-split` no longer charge master's newer files to a branch that is behind master.
- Negative: a job that uses `HEAD^1` needs the parent commit, so it checks out with `fetch-depth: 0` or fetches `$GITHUB_SHA` at depth 2.
- Negative: the gate does not see `FETCH_HEAD` or `origin/${{ github.base_ref }}` shapes in workflows, Python `subprocess` argument lists, a `git -C` argument that holds a space, or a bin base passed in a variable.

## References

- `bin/check-two-dot-diff-base`
- `bin/test-check-two-dot-diff-base`
- `.github/workflows/tests.yml`
- `.github/workflows/pr-meta-checks.yml`
- `.github/workflows/migration-safety.yml`
- `.github/workflows/e2e-tests.yml`

## Addendum 2026-12-27

The Consequences section says `bin/check-rules-byte-budget` stopped charging master's newer files to a branch. That held only in a checkout with full history. The `static-guards` job uses a shallow checkout, so the gate found no merge-base and still diffed from the tip of the base branch (a-jay85/IBL5-backlog#2451).

The gate now follows this decision in a shallow `pull_request` checkout. It diffs from `HEAD^1`, and fetches `$GITHUB_SHA` at depth 2 first when the checkout holds only one commit. It exits 2 when it cannot find that parent. Push runs and local runs keep the base they had. `bin/test-rules-byte-budget-ci-base` builds the shallow checkout and covers each path.
