---
description: PHPStan gate that bans unused imports and unreferenced public, protected and interface methods, with no baseline entries.
last_verified: 2026-12-02
---

# ADR-0310: Unused-code gate

**Status:** Accepted
**Date:** 2026-12-02

## Context

Backlog issue 1654 collected 10 review occurrences where unused imports or never-called methods reached review. PHPStan core already reports unused private members. It does not report unused imports, or public, protected, interface and abstract methods that nothing calls. Reviewers found those by hand.

## Decision

Two custom PHPStan rules close the gap. `BanUnusedImportRule` is token-based and file-local, and it is registered in `ibl5/phpstan.neon` and `ibl5/phpstan-tests.neon`. `BanUnusedCodeRule` with `MethodDeclarationCollector` reads method declarations from the analysed files and reads references by name from a disk scan of `ibl5/` and the repository `bin/`. It is registered in `ibl5/phpstan.neon` only. A method counts as referenced when its name follows `->` or `::` or appears in quotes anywhere in that tree, so tests and root PHP files count as callers.

The method rule skips private methods, magic methods, and methods that implement a vendor or built-in contract. `@api` in the method docblock, plus a line naming its caller, is the only escape. It lives on the method itself, so no baseline entry or `ignoreErrors` line exists for it. Identifiers are `ibl.unusedImport` and `ibl.unusedMethod`.

## Alternatives Considered

- **`shipmonk/dead-code-detector`.** A type-aware whole-program detector. Rejected because callers type against concrete classes here, which produced 661 flagged methods in the Phase 1 run, many of them interface-declared. Seeing test callers also needs a second whole-program config that CI does not run, plus a new dependency.
- **Slevomat `UnusedUses` through phpcs.** Rejected because it needs a new CI step, and the workflow files are out of bounds for this change.

## Consequences

- Positive: new unused imports and unreferenced methods fail `composer run analyse` before review.
- Positive: the escape sits on the method, so it cannot drift from the code it excuses.
- Negative: the name-based check misses a dead method whose name is used elsewhere, for example `toArray` and `reset` in production. It also misses a method that only a test calls, a never-overridden default, and shell code.
- Imports before the cleanup: Slevomat reported 60 and the gate reported 49. The gate found nothing Slevomat missed. It stayed silent on 11 Slevomat lines. In 5 of them the alias word also sits in a comment, so the gate counts it as used. The other 6 are Slevomat false positives in `scripts/jsbExport.php`.
- Methods before the cleanup: shipmonk reported 661 and the gate reported 2, both of which shipmonk also reported. The other 659 shipmonk methods share a name with a call somewhere in the tree, so the gate stays silent on them by design.
- Cleanup in this change: 49 unused imports removed across 44 files, and 2 unreferenced methods deleted (`Season2008Finals4Restore::generateFromRec` and `EngineShadowLoader::getTeamIdMap`). No method needed `@api`. Both baseline files are unchanged.
- Negative: PHPStan's result cache can hide a change in callers. The unreferenced-method rule only re-runs when a declaring file changes. A probe file that added a caller left the old finding in place. Deleting the resultCache.php file in PHPStan's tmp dir clears it. CI keys its cache on `phpstan-rules/**`, so a rule change starts fresh.

## References

- `ibl5/phpstan-rules/BanUnusedImportRule.php`
- `ibl5/tests/PHPStanRules/BanUnusedImportRuleTest.php`
- `ibl5/phpstan-rules/BanUnusedCodeRule.php`
- `ibl5/phpstan-rules/MethodDeclarationCollector.php`
- `ibl5/tests/PHPStanRules/BanUnusedCodeRuleTest.php`
- `ibl5/phpstan.neon`
- `ibl5/phpstan-tests.neon`
