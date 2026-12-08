---
description: ADR-0317. bin/check-playwright-weak-assertions flags three weak Playwright assertion shapes on the lines a pull request adds, and static-guards runs it against the PR base commit.
last_verified: 2026-12-03
---

# ADR-0317: Gate weak Playwright assertions on added lines

**Status:** Accepted
**Date:** 2026-12-02
**Deciders:** backlog#1639 plan

## Context

[backlog#1639](https://github.com/a-jay85/IBL5-backlog/issues/1639) collected 21 review threads about Playwright tests that pass while the page is broken. Three shapes repeat: a presence check on a `.first()` or `.last()` locator that nothing counts, a `>=` bound that sits below the number its own comment describes, and a test whose every matcher checks presence, absence, status 200, a loose count or header text. Master already holds many such lines, so a gate over the whole tree would be red on its first run.

## Decision

`bin/check-playwright-weak-assertions` scans every `*.spec.ts` under `ibl5/tests/e2e/` with three rules.

- `uncounted-first` flags a `toBeVisible` or `toBeAttached` check on a `.first()` or `.last()` locator, inline or through a `const` whose every later use is such a check, when the same test never counts that selector.
- `loose-min-bound` flags `toBeGreaterThanOrEqual(N)` when a comment within 3 lines above says N plus something more.
- `no-content-assertion` flags a test whose every matcher is presence, absence, status 200, a loose count or header text.

A locator that names data counts as content unless it targets a header: `getByText`, `getByLabel`, a literal `getByRole` name or `hasText`, an `href` selector, or an attribute value holding a digit. `no-content-assertion` skips a test that calls its own `assert*` or `expect*` helper. The PHP and console error checks do not count as such a helper. The two presence rules skip `ibl5/tests/e2e/smoke/` and `ibl5/tests/e2e/security/`.

`--pr` judges only what the pull request adds. `no-content-assertion` judges a test only when the PR adds its `test(` line or one of its assertion lines. A renamed spec is diffed against its old path, so a move alone flags nothing. The base is `--base`, then `origin/<name>` for the branch named in `branch.<current>.iblBase`, then `origin/master`. The gate reads `iblBase` the way `bin/lib/branch-base.sh` does, because a local branch can lag origin. The gate exits 2 when the base does not resolve to a commit. The diff starts at the merge base of the base and `HEAD`, so a line the base changed after the branch forked does not count as added. When the clone lacks that history, the diff starts at the base tip. The `static-guards` job in `.github/workflows/tests.yml` fetches the PR base commit at depth 1 and runs `--pr --base` against it. The step is skipped on a push. The marker `// e2e-hygiene-allow: <reason of 20+ chars>` on the flagged line, or the line above, suppresses a hit. `bin/test-check-playwright-weak-assertions` pins the behavior.

## Alternatives Considered

- A full-tree blocking gate with narrower patterns. Rejected because: the narrowed patterns still hit 387 lines in 78 existing specs, so the gate would be red on its first run.
- Fixing every existing hit in the same pull request. Rejected because: it turns one gate change into a sweep across 78 spec files.
- A deeper checkout for `static-guards`, either `fetch-depth: 0` or a three-dot merge-base diff that needs history. Rejected because: a full checkout slows every other step in the job, and the shallow clone lacks the history a merge-base diff needs. The gate still diffs from the merge base when the clone holds it.
- A new allow marker. Rejected because: `bin/check-e2e-hygiene` already defines `// e2e-hygiene-allow:` and its 20-character reason floor.
- Extending `bin/check-e2e-hygiene`. Rejected because: that gate scans whole files, while this one needs added-line logic at line and test-block level.

## Consequences

- Positive: 15 of the 21 review threads are now caught by a named rule and replayed as harness fixtures.
- Negative: an existing weak test stays until someone edits it.
- Negative: 6 threads need semantic review. Thread 4356522014 is a sort test that never compares row order. Thread 4343967674 asserts a card-text substring whose strength depends on the seed. Threads 4356757529 and 4356650618 are a POST with no read-back. Thread 4359260291 is a loop that can run zero times over a seed-dependent count. Thread 4359260296 accepts either items or the empty state.
- Negative: the pull request event's `base.sha` can trail master. The diff then also counts lines master added since, so a PR could see hits it did not write. A rebase and a new push clear it.

### Corpus measurements

At plan time (origin/master `65cf35e5f4`) the first draft of the rules hit 743 lines: 429 `uncounted-first`, 3 `loose-min-bound` and 311 `no-content-assertion`. The final rules hit 387 lines in 78 files: 124, 3 and 260.

On this branch (based on `0c93b5acdb`) the full tree has 390 hits in 78 files: 124 `uncounted-first`, 3 `loose-min-bound` and 263 `no-content-assertion`. After review, the gate reads a `.first()` chain across lines and through `.filter()` or nested parentheses, and it sees a count split across lines or held in a `const`. On `origin/master` `080e5816a9` that gives 394 hits: 128 `uncounted-first`. Five chains wrapped across lines or using `.filter()` are new hits. One helper outside any test is no longer a hit, because a `const` elsewhere in the file counts its selector. `--pr --base origin/master` finds no spec file on this branch and exits 0.

A sample of the first 10 `uncounted-first` hits and all 3 `loose-min-bound` hits matched the rule text. In the first 10 `no-content-assertion` hits, 8 matched and 2 were false positives. `auth.spec.ts` line 82 checks a redirect with `page.waitForURL`. `award-history.spec.ts` line 77 asserts an `href` locator held in a `const` and read as `name.first()`.

Replaying `--pr --base <sha>^` on the 20 most recent spec-touching merges gave 4 failing merges with 31 hits. The other 16 passed. The failing merges were `6fa308eb89` (25 hits), `0a2ad10889` (1), `fb8bf05cab` (3) and `c5531f71dc` (2).

| Label | Hits |
|---|---|
| `loose-min-bound`, matches the rule | 2 |
| Loose count or presence checks only, matches the rule | 20 |
| Absence checks plus generic presence checks. Matches the rule and is arguably a fair test | 7 |
| False positive: the assertion lives in `pressEnterInSimLength` or `submitFormAndAssertEffect` | 2 |

### Known limits

- The gate does not recognise a helper whose name does not start with `assert` or `expect`.
- The gate does not count `page.waitForURL` as an assertion.
- The gate resolves a `const` declaration only when `expect(` receives the bare name. `expect(name.first())` reads as generic presence.
- A state-class attribute check such as `[class*="dc-glow-"]` reads as generic presence.
- The gate finds a `.first()` chain by counting parentheses back from `.first()`. A selector string that holds an unbalanced parenthesis can hide the chain.
- A layout presence check, such as the sticky-column test in `career-leaderboards.spec.ts`, is a borderline hit.
- A pull request that only deletes a strong assertion, or edits only non-assertion lines, is not flagged.
- A mechanical sweep that rewrites old assertion lines gets those tests judged. Merge `6fa308eb89` would have failed with 25 hits. Such a sweep needs stronger assertions or allow markers.
- The "Prefer web-first assertions" example in `.claude/rules/playwright-tests.md` is a presence check on an uncounted `.first()`. The gate flags that shape when a pull request adds it outside the smoke and security folders.

## References

- `bin/check-playwright-weak-assertions`
- `bin/test-check-playwright-weak-assertions`
- `bin/lib/scan-scope.sh`
- `bin/check-e2e-hygiene`
- `.claude/rules/playwright-tests-detail.md`
