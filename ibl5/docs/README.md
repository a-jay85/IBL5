---
description: Index of all IBL5 project documentation.
last_verified: 2026-12-21
---

# IBL5 Documentation Index

This directory is the primary home for all project documentation.

## For New Contributors

1. Start with the [Main README](../../README.md) for project overview
2. Read [DEVELOPMENT_GUIDE.md](DEVELOPMENT_GUIDE.md) for coding standards and workflow
3. Check [STRATEGIC_PRIORITIES.md](STRATEGIC_PRIORITIES.md) for what to work on next

> The module refactoring effort is 100% complete; its history is archived under "Project Status" below ([REFACTORING_HISTORY.md](REFACTORING_HISTORY.md)) — read it only for historical context, not to orient on current work.

## Guides

| Document | Description |
|----------|-------------|
| [DEVELOPMENT_GUIDE.md](DEVELOPMENT_GUIDE.md) | Development standards, priorities, and workflow |
| [LEAGUE_RULES.md](LEAGUE_RULES.md) | The league rules the site must enforce, owned by the league owner |
| [CRITICAL_SITE_ACTIONS.md](CRITICAL_SITE_ACTIONS.md) | The fourteen site actions the owner says matter most, each with the E2E test that proves it |
| [DATABASE_GUIDE.md](DATABASE_GUIDE.md) | Schema reference and query patterns |
| [API_GUIDE.md](API_GUIDE.md) | REST API overview — auth, rate limiting, ETag caching, controller inventory |
| [DEVELOPMENT_ENVIRONMENT.md](DEVELOPMENT_ENVIRONMENT.md) | Docker setup, dependency caching, database connection |
| [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md) | Production ops — deploy, rollback, DB restore, logs, running without the harness |
| [DOCUMENTATION_STANDARDS.md](DOCUMENTATION_STANDARDS.md) | Documentation organization, lifecycle, and changelog policy |
| [TESTING_STANDARDS.md](TESTING_STANDARDS.md) | Testing philosophy and conventions |
| [decisions/README.md](decisions/README.md) | Architecture Decision Records (ADRs) — why each load-bearing decision was made |

## Project Status

| Document | Description |
|----------|-------------|
| [REFACTORING_HISTORY.md](REFACTORING_HISTORY.md) | Complete timeline of all 30 module refactorings |
| [STRATEGIC_PRIORITIES.md](STRATEGIC_PRIORITIES.md) | Post-refactoring roadmap and next priorities |
| [Changelog Policy](DOCUMENTATION_STANDARDS.md#changelog-policy) | No CHANGELOG file by decision. Where recent changes are recorded, and the filtered `git log` command that answers "what changed recently?" |

## Component Documentation

Component-specific docs live next to their code in `ibl5/classes/`:

- [Player/README.md](../classes/Player/README.md) - Player module architecture
- [BasketballStats/README.md](../classes/BasketballStats/README.md) - StatsFormatter usage
- [DepthChart/README.md](../classes/DepthChart/README.md) - DepthChart architecture
- [DepthChart/SECURITY.md](../classes/DepthChart/SECURITY.md) - Security patterns
- [Draft/README.md](../classes/Draft/README.md) - Draft module
- [Negotiation/README.md](../classes/Negotiation/README.md) - Negotiation module
- [ComparePlayers/README.md](../classes/ComparePlayers/README.md) - Compare module
- [Standings/README.md](../classes/Standings/README.md) - Standings module

Database migrations: [ibl5/migrations/README.md](../migrations/README.md)

## Archive

Historical documents (completed work summaries, superseded guides) are in [`archive/`](archive/):

- `DATABASE_OPTIMIZATION_GUIDE.md` - Completed optimization phases (all 5 phases done)
- `PRODUCTION_DEPLOYMENT_GUIDE.md` - One-time UTF-8 migration guide
- `DATABASE_VIEW_AUDIT.md` - Database view technical audit
- `COMPARE_PLAYERS_REFACTORING.md` - Compare Players module refactoring details
- `TEST_REFACTORING_SUMMARY.md` - Testing philosophy (absorbed into TESTING_STANDARDS.md)

Root-level `.archive/` contains 40+ older historical documents.

## Document Lifecycle

| Location | Purpose |
|----------|---------|
| `ibl5/docs/` | Active guides and project tracking |
| `ibl5/classes/Module/` | Component-specific architecture docs |
| `ibl5/docs/archive/` | Recently completed/superseded docs |
| `.archive/` | Older historical documents |

---
