---
description: ADR for BanDirectSeasonConstructionInFactoryRule, which stops a module factory from building Season with new
last_verified: 2026-11-30
---

# ADR-0295: Module Factories Do Not Build Season With `new`

**Status:** Accepted
**Date:** 2026-11-30

## Context

Review of PR #2800 flagged, in two threads, that some module factories built `new Season\Season` while others used `ModuleServices::season()`. A direct build repeats the settings, schedule, and sim-date queries in one request. It can also drop the `LeagueContext`, so an Olympics page reads IBL settings. The listed occurrence is fixed, and factories now use one of two accessors, but nothing stopped the pattern from coming back.

## Decision

A file under `ibl5/classes/Module/Factories/` must not run `new Season\Season(...)`. `BanDirectSeasonConstructionInFactoryRule` (identifier `ibl.factoryDirectSeasonConstruction`) enforces this on the resolved class name, so imported, aliased, and fully qualified forms all count. A factory uses `$this->services->season()` for the IBL Season. The container builds that entry without a `LeagueContext`. A factory whose Season must follow the current league uses `\Season\SharedSeason::get($db, $leagueContext)`.

## Alternatives Considered

- Require `ModuleServices::season()` only, as the backlog item first proposed. Rejected because that Season reads IBL settings, and several factories need the league's Season.
- Ban `new Season` in every directory. Rejected because the Updater, scripts, and `SharedSeason` itself build Season directly, and the backlog item covers factories only.

## Consequences

- Positive: A factory cannot add a second Season build through `new` without a visible exemption.
- Positive: No factory violates the rule today, so the baseline does not grow.
- Negative: Classes outside the factories directory are not checked. The convention in `ibl5/classes/Season/README.md` still covers them.
- Negative: The rule does not check which of the two accessors a factory picks.

## References

- `ibl5/phpstan-rules/BanDirectSeasonConstructionInFactoryRule.php`
- `ibl5/tests/PHPStanRules/BanDirectSeasonConstructionInFactoryRuleTest.php`
- `ibl5/classes/Season/SharedSeason.php`
- `ibl5/classes/Bootstrap/ConfigBootstrap.php`
- `ibl5/classes/Season/README.md`
- `ibl5/phpstan.neon`
