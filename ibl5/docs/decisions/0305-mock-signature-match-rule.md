---
description: Decision to check every test mock against the production class it replaces, with a PHPStan rule that compares public method signatures.
last_verified: 2026-12-02
---

# ADR-0305: Mock Signature Match Rule

## Status

Accepted

## Date

2026-12-01

## Context

Test mocks stand in for production classes. `ibl5/tests/WideUnit/Mocks/Season.php` replaces `Season\Season` through a `class_alias()` call in `TestAliasesBootstrap.php`. Under `phpstan-tests.neon`, the stub `mock-aliases.stub.php` makes PHPStan's `ReflectionProvider` resolve `Season\Season` to the mock. Every call in a test is therefore checked against the mock's signatures and never against the production signatures.

That let a mock drift without any check noticing. PR 143 dropped a `$db` parameter from a production signature. The mock kept its old shape, so tests still passed against a class that no longer matched production. The same drift shows up as a static method in the mock where production has an instance method.

A runtime check cannot catch this. By the time a test runs, the alias is already in force and the production class is no longer loaded.

## Decision

Add `PHPStanRules\RequireMockSignatureMatchesRule` (`ibl5/phpstan-rules/RequireMockSignatureMatchesRule.php`). It runs under both `phpstan.neon` and `phpstan-tests.neon`.

**Pairing.** The rule pairs a mock with its production class in two ways.

- A `class_alias(<Tests\ class>, <production name>)` call. Both arguments must be literal (a string or `::class`).
- A class under the tests root that declares a production FQCN, such as `tests/SameNameStandIn.php` declaring `MockSigFixture\Ledger`.

**Reading the sources.** The rule parses the production file and the mock file itself, using php-parser with PSR-4 path mapping. It skips `ReflectionProvider`, because under the test config reflection returns the mock for the production name. It calls `DependencyTracker::trackFileDependency()` for every file it reads, so the result cache re-checks the pair when either file changes. It also tracks the production path when that file does not exist yet.

**What it reports.**

- A mock parameter that is dropped, renamed, or made required where production makes it optional.
- A static/instance mismatch.
- A return type that differs from production.
- A parameter type that does not widen production's type. Widening is allowed: untyped, `mixed`, `object` over a single class type, or the production type plus `null`.
- A public method in the mock that production does not have.
- A pair the rule cannot read: a non-literal `class_alias()` argument, a missing mock file, a production file that does not declare the class, or a production ancestor outside `classes/`.

Production-only methods are allowed, because a mock may cover only part of the production class. A mock that extends the production class is skipped.

**Escape hatch.** The rule anchors every error to a single line. For a `class_alias()` pair that line is the `class_alias()` call in `TestAliasesBootstrap.php`. For a same-name stand-in it is the class start line. A commented `@phpstan-ignore ibl.mockSignatureMismatch (reason)` goes on that line and silences every drift for that mock. A comment on the mock method matches nothing. `reportIgnoresWithoutComments` already requires the reason.

**First run.** The rule's first run found three drifts in `TestAliasesBootstrap.php`, all on the `Season` mock. The same PR fixes them. The mock constructor now matches production, and the mock-only `getSeasonPhase()` and `getSeasonEndingYear()` methods are gone. The PR also deletes the unused `Discord` mock under `tests/WideUnit/Mocks/`.

## Alternatives Considered

- Use `ReflectionProvider` to read both classes. Rejected. Under `phpstan-tests.neon` it resolves the production name to the mock, so both sides of the comparison would be the mock.
- Write a PHPUnit test that loads both classes by reflection. Rejected. The alias replaces the production class before any test can load it, and PHPUnit only runs when someone runs it. PHPStan already runs on every pull request.
- Make each mock implement an interface shared with production. Rejected. It needs an interface for every mocked class and edits to production code for a test-only concern.
- Require an exact type match with no widening. Rejected. Mocks often use `object` or `mixed` on purpose so they can accept test doubles, and an exact match would force noisy ignores.

## Consequences

- A production signature change that a mock does not follow now fails `composer run analyse:tests` with a message that names both methods.
- Each new mock alias must use literal class names. A dynamic `class_alias()` call is reported.
- The rule reads two files per mock pair on a cold run. The result cache skips them on a warm run.
- A mock method added for a test helper must be non-public, or the mock's anchor line needs a commented ignore.

## References

- `ibl5/phpstan-rules/RequireMockSignatureMatchesRule.php`
- `ibl5/tests/PHPStanRules/RequireMockSignatureMatchesRuleTest.php`
- `ibl5/tests/WideUnit/Mocks/Season.php`
- ADR-0295: Ban direct Season construction in factories
- [backlog#1650](https://github.com/a-jay85/IBL5-backlog/issues/1650)
