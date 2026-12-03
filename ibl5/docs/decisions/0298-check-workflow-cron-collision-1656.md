---
description: ADR-0298. A CI lint gate, bin/check-workflow-cron-collision, fails when two workflows that use the same webhook secret share an identical cron string. A test harness runs before the gate in the tests workflow.
last_verified: 2026-12-01
---
> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0298: CI gate for identical crons on workflows that share a webhook secret

**Status:** Accepted
**Date:** 2026-12-01
**Deciders:** post-plan harness (auto-draft)

## Context

PR [#3373](https://github.com/a-jay85/IBL5/pull/3373) moved `.github/workflows/flake-report.yml` and `.github/workflows/log-review.yml` onto the same cron, and both post to `secrets.DISCORD_REVIEWS_WEBHOOK_URL`. Two workflows on one cron fire at the same moment. Discord rate-limits each webhook, so one of the two posts can fail. Both workflows call `.github/actions/notify-discord/action.yml` with `fail-on-delivery: 'false'`, so the failed post drops without any error in CI. Backlog issue [backlog#1656](https://github.com/a-jay85/IBL5-backlog/issues/1656) asked for a check that catches the pattern before it ships.

`bin/adr-check` flagged this PR because it adds two new `bin/` scripts of 50 or more lines: the gate `bin/check-workflow-cron-collision` and its harness `bin/test-check-workflow-cron-collision`.

## Decision

`bin/check-workflow-cron-collision` scans every `*.yml` and `*.yaml` file in `.github/workflows/`, or in a directory passed as its one argument. For each file it collects every `secrets.<NAME>` whose name contains `WEBHOOK`, anywhere in the file outside comments. It also collects the cron strings inside the top-level `on:` block. It fails when two different files share an exact cron string and a webhook secret name. Single quotes, double quotes, and unquoted values compare as one string. A repeat inside one file never counts. The scanner is a POSIX awk program, so it runs the same under mawk on Ubuntu and BSD awk on macOS. The gate exits 0 when clean, 1 on a collision, 2 on bad usage, and 3 when it cannot verify, such as a missing directory, no workflow files, or an awk crash.

`bin/test-check-workflow-cron-collision` builds throwaway workflow directories with `bin/lib/harness.sh`. It holds the PR 3373 occurrence, one-change mutations that turn it green, passing shapes, and fail-closed cases. `.github/workflows/tests.yml` runs the harness first and the gate second, next to `bin/check-workflow-run-interpolation`, so a broken matcher fails CI before the gate can pass by mistake.

## Alternatives Considered

- **Match fire times.** Expand each cron and flag any two schedules that fire in the same minute. Rejected because the known failure used identical strings, and a cron expander in awk adds a large parser for cases nobody has hit.
- **Fail loudly on send.** Set `fail-on-delivery` to true on scheduled posts. Rejected because a Discord outage would then turn scheduled jobs red, and those jobs chose a quiet send on purpose.
- **Code review only.** Note the rule in the schedule comment and let reviewers catch it. Rejected because a reviewer missed it on PR 3373, and the backlog issue asked for a mechanical check.

## Consequences

- Positive: a new workflow that copies the cron and webhook of an existing one now fails CI with both file names, the cron, the secret, and a fix hint.
- Positive: the gate fails closed. A missing directory, an empty one, or an awk crash exits 3 and never reads as clean.
- Negative: two different cron strings that fire at the same minute still pass.
- Negative: a webhook secret that a workflow reaches only through `secrets: inherit` is not traced, and a secret whose name lacks `WEBHOOK` is not checked.

## References

- `bin/check-workflow-cron-collision`
- `bin/test-check-workflow-cron-collision`
- `bin/lib/harness.sh`
- `bin/check-workflow-run-interpolation`
- `.github/workflows/tests.yml`
- `.github/workflows/flake-report.yml`
- `.github/workflows/log-review.yml`
- `.github/actions/notify-discord/action.yml`
- `.claude/rules/meta-tooling-bar.md`
- PR [#3373](https://github.com/a-jay85/IBL5/pull/3373)
- Backlog issue [backlog#1656](https://github.com/a-jay85/IBL5-backlog/issues/1656)
