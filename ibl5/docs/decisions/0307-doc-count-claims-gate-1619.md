---
description: ADR-0307. A CI gate, bin/check-doc-counts, checks the line, test and byte counts that a PR adds to docs and bin/ comments against the tree. It is on-touch only, like bin/check-prose --since, and a built-in self-test runs in the static-guards job.
last_verified: 2026-12-07
---

# ADR-0307: CI gate for line, test and byte counts in docs

**Status:** Accepted
**Date:** 2026-12-01
**Deciders:** owner

## Context

Backlog issue [backlog#1619](https://github.com/a-jay85/IBL5-backlog/issues/1619) collected `8` review threads that all found the same defect. A doc stated a line, test or byte count that the tree no longer matched. Three examples show the range. A refactor note said `462 → 69 lines` for a file that had `73` lines. A README said `20 tests` for a test file with `19` test methods. A script comment said `31086 of 31232 B` for a file of `34696` bytes.

Reviewers caught each one by hand. Nothing in CI compared a stated count with the file it described.

## Decision

Add `bin/check-doc-counts`, a Python 3 script that uses only the standard library. It is on-touch only and follows the shape of `bin/check-prose --since`: it checks the counts on lines a PR adds, and existing lines stay as they are until someone edits them.

The script has nine rules: `line-count-stale`, `line-count-unbound`, `reduction-percent-unbound`, `reduction-percent-mismatch`, `test-count-stale`, `test-file-missing`, `test-basename-ambiguous`, `suite-total` and `byte-size-stale`.

Three history rules let a true historical claim pass. A delta claim passes, meaning a line with a signed number or a verb such as added, removed, dropped or moved. One verb list, `HISTORY_VERBS`, serves both sides of the claim, so `dropped 40 lines` and `40 lines were dropped` pass alike. A claim carried over unchanged from a removed line in the same doc passes when it names the same file. A suite snapshot with an ISO date passes.

A line count binds only to a path or a unique basename on the same line. Without one, the rule fails and the hint says to name the file. A file name has a listed extension, or it is a repo path that exists, such as an extensionless `bin/` script. A bare `(N lines)` binds only when the line names exactly one file and that file has no size of its own beside it. A word such as `new` or `failing` between the number and `tests` marks a partial count, so the gate skips it. The word `new` before a claim describes the current state, so it does not make the claim history. A line can opt out with `count-ok: <reason>`, where the reason has `10` or more characters.

The script never verifies a suite total, because the DB-less CI job cannot run PHPUnit. A new undated total fails and points at `composer test`.

The script skips these paths whole: the decisions directory, archive directories, `-snapshots` directories, `vendor`, `node_modules` and the script itself.

CI placement has two parts. `--self-test` runs in the `static-guards` job of `.github/workflows/tests.yml`. `--since` runs in `.github/workflows/pr-meta-checks.yml`, because `static-guards` checks out at depth `1` and lacks the PR base commit. That step passes `--since=HEAD^1`. CI checks out the PR merge commit, and its first parent is the master it was built on. The stored `pull_request.base.sha` can be older, and then the gate reads master's newer lines as the PR's own. This departs from the wording of the issue, which asked for one placement.

## Alternatives Considered

- **Full-tree scan with a per-doc allowlist.** Check every doc on every run. Rejected because master holds `96` stale per-file claims, mostly in history docs, so the gate would fail master on day one and the allowlist would drift.
- **Extend `bin/check-docs`.** Add the rules to the existing doc gate. Rejected because it is a PHP full-scan gate keyed on frontmatter docs. This gate needs removed-line pairing, `bin/` comment scanning and PHP test-method counting. `bin/check-prose` already has the matching on-touch CLI and inline-fixture shape.

## Consequences

- Negative: history docs keep their stale figures until someone edits those lines.
- Negative: a suite total in a listed shape must point at `composer test` or carry an ISO run date.
- Negative: a line count in running prose, a coverage figure and an assertion count stay unchecked.
- Positive: a PR that adds a stale count fails with the file, line, rule and a hint, and the check costs no DB or PHPUnit run.
- Positive: the false-positive rate is low. Over `45` days of added markdown lines on origin/master (`518` commits, with archive, decisions and vendor excluded), matching any `N lines` hit `13` lines in `10` commits, mostly ordinary prose such as `rebound 104 lines`. The final narrow line, percent and suite-total shapes hit `0` lines. The test-count shape hit `4` lines in `1` commit, all per-file claims in `ibl5/classes/Player/README.md`. Over `45` days of `bin/` history (`457` commits), the byte shape matched `2` added comment lines, both versions of one comment.

## References

- `bin/check-doc-counts`
- `bin/check-prose`
- `bin/check-docs`
- `.github/workflows/tests.yml`
- `.github/workflows/pr-meta-checks.yml`
- Backlog issue [backlog#1619](https://github.com/a-jay85/IBL5-backlog/issues/1619)
