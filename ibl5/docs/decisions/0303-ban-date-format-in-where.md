---
description: A PHPStan rule bans DATE_FORMAT() around a bare column in a WHERE or HAVING predicate, because it defeats the column's index.
last_verified: 2026-12-01
---

# ADR-0303: Ban `DATE_FORMAT()` Around a Column in WHERE or HAVING

**Status:** Accepted
**Date:** 2026-12-01
**Deciders:** A-Jay

## Context

- A function wrapped around a column in a WHERE or HAVING predicate stops MySQL from using an index on that column. The query scans the table instead.
- The PR 3351 review caught `DATE_FORMAT(b.game_date, '%m-%d') IN (...)` inside a class-constant concat whose WHERE lived in a different constant. Master now filters a generated `month_day` column.
- Backlog issue 1634 also listed the SimRecap transaction-date filter. That filter is `STR_TO_DATE(CONCAT(...))` with no `DATE_FORMAT`, so the issue grouped it with the first occurrence by mistake. This rule leaves it alone, and the fixture `AllowedQueries.php` pins that.
- A rule that looks for WHERE in the same string literal cannot see the first occurrence, so the rule works on the whole concat chain.

## Decision

Add `BanDateFormatInWhereRule` (identifier `ibl.dateFormatInWhere`) plus the helper `DateFormatPredicateScanner`, both under `ibl5/phpstan-rules/`.

The rule collects each concat chain from its holder node (class constant, assignment, `.=`, return, call argument) and flattens it into one string. A sentinel byte marks each spot where a PHP expression stood. The scanner masks quoted text. It reports a `DATE_FORMAT(` call whose first argument is a bare or qualified column when the nearest clause keyword to its left, at paren depth 0, is WHERE or HAVING. With no clause keyword in view, it reports the call only when the word before it is AND, OR, NOT or XOR.

## Alternatives Considered

- **Single-literal rule.** Look for WHERE in the same string literal, as `OrderByRequiresUniqueTiebreakerRule` does. Rejected because: it cannot see a WHERE held in another class constant.
- **Allowlist parameter and path filter.** Let a path opt out of the rule. Rejected because: the live tree has zero hits, so there is nothing to allow.
- **Ban every date function in a predicate.** Cover `MONTH()`, `YEAR()`, `TO_DAYS()`, `DATE_ADD()` and `STR_TO_DATE()` too. Rejected because: eight repositories wrap a column in those today, and the issue asked for no new baseline entry.

## Consequences

- Positive: new SQL that filters on a formatted column fails `composer run analyse`. The fix is a range on the raw column or a generated column.
- Positive: the full tree analyses clean and neither baseline file changes.
- Negative: these shapes are deliberate false negatives. JOIN ... ON predicates, a column wrapped in a second function, SQL held in array literals or ternaries, and class constants resolved across files are out of scope.
- Negative: a condition-list entry that starts with the call, such as `$where[] = "DATE_FORMAT(t.d, '%Y') = ?"` joined later with `implode(' AND ', $where)`, shows the rule no keyword and no connector, so it passes. `ibl5/classes/Api/Repository/ApiPlayerRepository.php` and `ibl5/classes/CareerLeaderboards/CareerLeaderboardsRepository.php` build predicates this way today, with no `DATE_FORMAT`.
- Revisit: widen the rule to other date functions once those sites are rewritten.

## References

- `ibl5/phpstan-rules/BanDateFormatInWhereRule.php`
- `ibl5/phpstan-rules/DateFormatPredicateScanner.php`
- `ibl5/tests/PHPStanRules/BanDateFormatInWhereRuleTest.php`
- `ibl5/tests/PHPStanRules/DateFormatPredicateScannerTest.php`
- `ibl5/docs/decisions/0083-order-by-requires-unique-tiebreaker.md`
