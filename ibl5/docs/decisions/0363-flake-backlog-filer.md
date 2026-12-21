---
description: Weekly local launchd job that files or comments on one private backlog issue for each E2E test that flaked in 3 or more CI runs in the last 7 days.
last_verified: 2026-12-21
---

# ADR-0363: Weekly backlog filer for flaky E2E tests

**Status:** Accepted
**Date:** 2026-12-21

## Context

The E2E workflow records each test that passes only on retry in the `flake-ledger` CI artifact, which keeps 90 days of records. The only consumer was the Discord post from `.github/workflows/flake-report.yml`. A post assigns the fix to nobody, so burndown never picked these tests up. The post counts runs over the whole ledger, so old flakes stay in it for up to 90 days.

## Decision

Add `bin/flake-backlog-filer` and run it from launchd on the owner's Mac (`com.ibl5.flake-backlog-filer`, Sunday 10:20 local time, installed from the main checkout only). It uses the owner's `gh` login.

- **Window.** The filer keeps records dated from 7 days before today through today, in UTC dates.
- **Threshold.** A test qualifies when it flaked in 3 or more distinct CI runs. `ibl5/bin/flake-ledger-report` does the counting.
- **Identity.** Each issue body ends with `<!-- flake-backlog:key=<spec>|<title> -->`, the format that [backlog#2586](https://github.com/a-jay85/IBL5-backlog/issues/2586) already uses. The last such marker in a body decides its key. New issues get the `e2e` label.
- **Open issue.** The filer comments with only the runs that the body and comments do not already link. With no new run it writes nothing. When several open issues share a key, it comments on the lowest number.
- **Closed issue.** With no open issue for the key, the filer opens a new one only when 3 or more runs are dated after the close day. The new body names the earlier issue.
- **Fail closed.** A failed, malformed, or possibly truncated read exits 1 before the first write. A failed write stops the run and leaves earlier writes in place.
- **Unsafe text.** Spec paths and titles come from test output. The filer skips a candidate with a control character, an empty title, a spec that is not a plain `.spec.ts` or `.spec.js` path, or a title holding comment or marker text. It processes the other candidates and then exits 1.

`--dry-run` reads everything and writes nothing. `--verify-schedule` proves the job fires under launchd with a one-off dry run.

## Alternatives Considered

- **A CI workflow that writes the issues.** It needs no local job. Rejected because no CI token is proven to write to the private backlog.
- **Grouping the ledger again inside the filer.** The filer would not depend on the report's JSON output. Rejected because `ibl5/bin/flake-ledger-report` owns the counting, and two copies could disagree.

## Consequences

- Positive: each test over the threshold gets a weekly issue or comment that burndown can act on.
- Positive: the key marker stops a second open issue for the same test.
- Negative: a week in which the owner's Mac is off at the scheduled time gets no run.
- Negative: renaming a spec or a test title changes the key, so the next run can open a second issue.
- Negative: the job installs through the `bin/post-merge-steps/flake-backlog-filer-install` after-merge step, and `bin/launchd-health-check` alerts on the expected job until that step runs.

## References

- `bin/flake-backlog-filer`
- `bin/test-flake-backlog-filer`
- `ibl5/bin/flake-ledger-report`
- `ibl5/bin/parse-playwright-flakes`
- `bin/post-merge-steps/flake-backlog-filer-install`
- `ibl5/docs/decisions/0205-weekly-finding-class-scan.md`
