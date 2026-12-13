---
description: Raise the Lighthouse score floors to just under the scores the site holds today (performance 0.70 warn, accessibility 0.93 error, best practices 0.90 warn) and pin the two copies of the floors equal with a unit test.
last_verified: 2026-12-13
---

# ADR-0345: Raise the Lighthouse score floors to today's scores

**Status:** Accepted
**Date:** 2026-12-13
**Deciders:** owner

## Context

The weekly Lighthouse audit flags a page only when a category score drops below a floor in `Cli\LighthouseThresholds`. The floors were performance 0.6, accessibility 0.85 and best practices 0.8. In the last six weekly audits (2026-11-01 to 2026-12-06, 64 or 65 URLs each) the worst page scored performance 0.70 to 0.76, accessibility 0.95 and best practices 0.92 or 0.93. A page could lose 10 performance points, or 10 accessibility points, and the audit issue would still show all green. The same floors also live in `ibl5/.lighthouserc.json` for a local `lhci autorun`, and nothing kept the two copies equal.

## Decision

Set the floors just under the worst score of recent weeks:

| Category | Level | Old floor | New floor | Worst page, last 6 weeks |
|---|---|---|---|---|
| performance | warn | 0.6 | 0.7 | 0.70 to 0.76 |
| accessibility | error | 0.85 | 0.93 | 0.95 |
| best-practices | warn | 0.8 | 0.9 | 0.92 to 0.93 |

`LighthouseThresholdsTest::testLighthouseRcAssertionsMatchThresholds` fails when `ibl5/.lighthouserc.json` `assert.assertions` differs from `LighthouseThresholds::THRESHOLDS`.

## Alternatives Considered

- **Performance floor at 0.75.** Closer to today's scores. Rejected because the audit runs each URL once (`numberOfRuns: 1`), and one-run performance scores move a few points week to week, so 0.75 would flag noise.
- **Add LCP, TBT and page-weight limits now.** Rejected for this change because the audit report reads only category scores from the manifest. Metric limits need the report to read each page's full Lighthouse result, which is a larger change.
- **Ratchet the floors up automatically.** Rejected for now; a hand raise is enough until the floors have fired at least once.

## Consequences

- Positive: a drop of more than about 3 to 6 points on the worst page now shows a yellow or red cell in the weekly audit issue.
- Negative: the performance warn can fire on one-run noise for the slowest pages (`/index.php` scored 0.73 on 2026-12-06).
- Negative: the floors still only colour the audit issue. No PR or merge check reads them.

## References

- `ibl5/classes/Cli/LighthouseThresholds.php`
- `ibl5/.lighthouserc.json`
- `ibl5/tests/Cli/LighthouseThresholdsTest.php`
- `ibl5/classes/Cli/LighthouseAuditReportFormatter.php`
- `.github/workflows/lighthouse-audit.yml`
- `.claude/rules/lighthouse-pr-comments.md`
