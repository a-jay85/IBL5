---
description: ADR-0342. bin/check-pipe-without-pipefail fails a workflow pipeline whose last stage is tail or head when no pipefail is in effect. It scans every run block under .github/workflows/.
last_verified: 2026-12-12
---

# ADR-0342: Gate workflow pipelines ending in tail or head without pipefail

**Status:** Accepted
**Date:** 2026-12-12
**Deciders:** backlog#1720 plan

## Context

A GitHub Actions `run:` step with no `shell:` key runs under `bash -e {0}`, which has no pipefail. A pipeline that ends in `tail` or `head` then returns that command's status, so a failed build upstream leaves the step green. [backlog#1720](https://github.com/a-jay85/IBL5-backlog/issues/1720) records three such sites that PR 3438 fixed. At plan time the live workflows held four lines that pipe into `tail` or `head`, and none of them masks a failure. No existing gate checks workflow run blocks for this property, so there was no host to extend.

## Decision

`bin/check-pipe-without-pipefail` (Python 3, standard library) scans every run block under `.github/workflows/` and runs in the `static-guards` job of `.github/workflows/tests.yml`. It flags a pipeline whose last stage is `tail` or `head` when no pipefail is in effect. Pipefail is in effect when the step shell is `bash`, when a custom shell's own arguments turn it on (`bash -eo pipefail {0}`), or when a `set -o pipefail` form ran earlier in the same scope. A heredoc body is its own scope and starts with pipefail off. `sh`, `bash {0}` and `bash +o pipefail {0}` have no pipefail. A shell whose program is not a POSIX shell (python, pwsh, node) is skipped. A trailing `|| true` passes, and so does `# pipefail-ok: <reason, 15+ chars>` on the statement. A command substitution inside double quotes is scanned as code. The fix text gives `head` its own advice, `sed -n '1,Np'` or saving the output first, because under pipefail a `head` that quits early can kill the producer with SIGPIPE and fail the step.

## Alternatives Considered

- **Add a diff-scoped mode for `bin/`.** Rejected because every recorded incident sat in a workflow run block, and `bin/` scripts set pipefail file-wide, which needs a different parser.
- **Flag any pipe into `tail` or `head`.** Rejected because a mid-pipeline `head` does not decide the status, and pipefail there would turn a harmless SIGPIPE into a red step.
- **Write it in bash and awk.** Rejected because YAML block scalars, quotes, parentheses and heredoc scopes are fragile in awk.
- **Extend `bin/check-pipefail-grep-q`.** Rejected because that gate scans added `bin/` lines for a different rule.

## Consequences

- Positive: the live tree has no finding at merge, so no workflow needs a marker.
- Positive: the gate's `# gate-backtest-argv:` header gives the post-plan backtest its replay spec.
- Negative: `defaults.run.shell` is not read. A step that relies on it gets a false finding, fixed by a step-level `shell: bash` or the marker.
- Negative: composite actions under `.github/actions/` are out of scope.
- Negative: a pipeline inside a quoted `bash -c` string is not scanned.

## References

- `bin/check-pipe-without-pipefail`
- `bin/test-check-pipe-without-pipefail`
- `.github/workflows/tests.yml`
- `.claude/rules/shell-pipefail-grep.md`
