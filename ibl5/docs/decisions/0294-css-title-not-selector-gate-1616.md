---
description: ADR-0294. A CI lint gate, bin/check-css-title-not-selectors, fails any CSS selector whose :not() excludes .player-view-table__title without also excluding .stats-table-header, because styleTable() renames the title cell class. A test harness runs before the gate in the tests workflow.
last_verified: 2026-11-30
---
> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0294: CI gate for title-cell :not() selectors in player-cards.css

**Status:** Accepted
**Date:** 2026-11-30
**Deciders:** post-plan harness (auto-draft)

## Context

`PlayerStatsCardView::styleTable()` in `ibl5/classes/Player/Views/PlayerStatsCardView.php` renames the title cell class from `.player-view-table__title` to `.stats-table-header`. A rule in `ibl5/design/components/player-cards.css` that skips the title with `:not(.player-view-table__title)` still matches the renamed cell. That rule then overrides the title padding.

Reviewers flagged this shape four times on PR [#2897](https://github.com/a-jay85/IBL5/pull/2897). Two threads hit the edge-padding rule for `td:first-child` and `td:last-child`. Two more hit the mobile padding rule inside `@media (max-width: 640px)`. Backlog issue [backlog#1616](https://github.com/a-jay85/IBL5-backlog/issues/1616) asked for a check so the next edit to that stylesheet cannot repeat the mistake.

`bin/adr-check` flagged this PR because it adds two new `bin/` scripts of 50 or more lines: the gate and its test harness.

## Decision

`bin/check-css-title-not-selectors` scans CSS files, by default `ibl5/design/components/player-cards.css`. In each selector, when any `:not()` argument names `.player-view-table__title`, some `:not()` argument of the same selector must be `.stats-table-header`, with an optional type selector in front. The list form and the chained form both pass. The scanner is a POSIX awk program that reads one character at a time. It ignores comments and string contents, skips at-rule preludes, and checks the rules inside at-rule blocks. It exits 0 when clean, 1 on a violation, and 2 on a usage error, a missing file, or CSS it cannot parse, such as an unterminated comment, string, or bracket.

`bin/test-check-css-title-not-selectors` holds inline fixtures copied from the four PR 2897 review threads, plus other failing shapes, passing shapes, and fail-closed cases. The `tests.yml` workflow runs the harness first and the gate second, so a broken matcher fails CI before the gate can pass by mistake. The gate follows the shape of the other `bin/check-*` scripts that the same workflow runs, such as `bin/check-claude-cli-invocation`.

## Alternatives Considered

- **Rename the class in one place.** Change `styleTable()` so the title cell keeps one class name. Rejected because this PR is a lint gate for the existing markup, and a markup change would touch the player views and their visual tests.
- **Use a full CSS parser.** Add a Node or PHP CSS parser dependency to read selectors. Rejected because the rule needs only selector text and bracket depth, and a new dependency adds install steps to CI for one check.
- **Rely on code review.** Leave the rule in a doc and let reviewers catch it. Rejected because reviewers already caught it four times on one PR, and the backlog issue asked for a mechanical check.

## Consequences

- Positive: a `:not()` that names only the old title class now fails CI with the file, line, selector, and the fix to write.
- Positive: the gate fails closed. A missing file or unparseable CSS exits 2, and a copy of the gate in a tree without the stylesheet does not pass.
- Negative: the gate knows only this one pair of class names. A future class rename elsewhere needs its own check.
- Negative: the awk scanner is a small custom CSS reader. Unusual CSS syntax may need new fixtures and parser changes.

## References

- `bin/check-css-title-not-selectors`
- `bin/test-check-css-title-not-selectors`
- `ibl5/design/components/player-cards.css`
- `ibl5/classes/Player/Views/PlayerStatsCardView.php`
- `.github/workflows/tests.yml`
- `.claude/rules/meta-tooling-bar.md`
- PR [#2897](https://github.com/a-jay85/IBL5/pull/2897)
- Backlog issue [backlog#1616](https://github.com/a-jay85/IBL5-backlog/issues/1616)
