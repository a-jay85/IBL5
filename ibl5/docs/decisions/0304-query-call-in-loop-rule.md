---
description: BanQueryCallInLoopRule reports an export build or a base-repository fetch that runs once per loop iteration, with an inline ignore for justified cases.
last_verified: 2026-12-01
---

# ADR-0304: Ban export and repository fetch calls that run once per loop iteration

**Status:** Accepted
**Date:** 2026-12-01

## Context

[backlog#1641](https://github.com/a-jay85/IBL5-backlog/issues/1641) grouped eight review threads about a query or export rebuilt once per loop iteration. A scan of master on 2026-11-30 counted 1615 method calls inside loop bodies. Most are per-item work that should stay, so a rule needs a narrow match.

## Decision

`BanQueryCallInLoopRule` (identifier `ibl.queryCallInLoop`) reports two lexical shapes inside a loop's per-iteration region. The first is an export-build name on any receiver: `buildRows`, a name starting `export` plus an uppercase letter, or a name ending `ForExport`. The second is `$this->fetchAll` or `$this->fetchOne` in a `Database\BaseMysqliRepository` subclass. A foreach iterable and a for initializer run once, so the rule skips them. Closures, arrow functions, nested functions and classes end the loop region. A justified per-iteration call takes an inline `@phpstan-ignore ibl.queryCallInLoop (reason)`. Baseline entries are not used for this identifier.

## Alternatives Considered

- **Receiver-type match.** Flag any call on a repository-typed receiver. Rejected because it hit 77 calls on master, mostly legitimate per-item writes and reads.
- **Call-graph analysis.** Follow methods across classes. Rejected because no existing rule does it, and six of the eight threads are cross-method shapes whose code is fixed, unmerged or deliberate.

## Consequences

- Positive: a new export rebuild or repository fetch inside a loop fails analyse until someone justifies it.
- Positive: two live sites carry inline ignores, and `reportUnmatchedIgnoredErrors` fails analyse if the rule stops matching them.
- Negative: the rule is preventive. Neither live site is a bug: GoogleSheetRefreshWorker rebuilds per GM on purpose, and SchemaValidator runs one lookup per schema assertion.
- Negative: six of the eight threads stay invisible to the rule. Fixtures pin them as known not flagged.

## References

- `ibl5/phpstan-rules/BanQueryCallInLoopRule.php`
- `ibl5/tests/PHPStanRules/BanQueryCallInLoopRuleTest.php`
- `ibl5/classes/GoogleSheets/GoogleSheetRefreshWorker.php`
- `ibl5/classes/Migration/SchemaValidator.php`
