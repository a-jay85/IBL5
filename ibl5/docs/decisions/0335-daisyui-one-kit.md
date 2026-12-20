---
description: daisyUI d- parts are the one design kit for new markup. bin/check-design-kit fails a PR whose added PHP view lines use an old ibl- twin, a new ibl- part, or a new class family without a design-ok reason.
last_verified: 2026-12-09
---

# ADR-0335: daisyUI is the one kit for new markup

**Status:** Accepted
**Date:** 2026-12-09

## Context

Agents built UI badly with two half-kits. daisyUI is a stock kit that models know. PR [#4642](https://github.com/a-jay85/IBL5/pull/4642) invented four `offseason-step-*` classes and used `ibl-btn`.

## Decision

daisyUI `d-` parts are the one kit for new markup. `bin/check-design-kit` is a hard CI gate over added PHP view lines, with the twin list, family test and escape from `.claude/rules/css-architecture.md` § One kit. Old pages convert on touch. Of 783 PRs merged in the 30 days to 2026-12-09, 7 would have been affected. `ibl-*` CSS stays while any page uses it, and the `d-` prefix stays.

## Alternatives Considered

- A diff mode of `bin/check-design-system`. Rejected because that script is a whole-tree bash scan, and a diff parser would strain it.
- Ask the built stylesheet whether a class exists. Rejected because `ibl5/themes/IBL/style/style.css` is untracked, and building it would add Node to the meta-checks job.
- An advisory check that never fails. Rejected because the owner asked for a check that fails a PR.

## Consequences

- Positive: a PR can no longer add a page-specific class family without a written reason.
- Negative: two open PRs failed the check on 2026-12-09, [#4642](https://github.com/a-jay85/IBL5/pull/4642) and [#3495](https://github.com/a-jay85/IBL5/pull/3495). Each must convert its new lines or add `design-ok: <reason>` before it can merge. The other ten open PRs passed, and the census read all of them.
- Negative: an invented family whose root matches a `TAILWIND_ROOTS` word passes.
- Negative: a made-up `d-` name passes here. `bin/check-missing-style` (ADR-0334) fails it under `ibl5/classes/`, and nothing checks it under `ibl5/modules/`, `ibl5/blocks/` or `ibl5/themes/`.
- Negative: a `class=` attribute split over two lines is not read.
- Negative: `ibl5/jslib/trading-roster-tabs.js`, `ibl5/jslib/trade-review-preview.js` and `ibl5/jslib/trade-roster-preview.js` select `.ibl-tab` and toggle `ibl-tab--active`. A PR that rewrites a trade tab line must change those scripts too, or keep the class and add `design-ok: <reason>`.

## References

- `bin/check-design-kit` and its harness `bin/test-check-design-kit`
- `.claude/rules/css-architecture.md` § One kit
- `.github/workflows/pr-meta-checks.yml`
