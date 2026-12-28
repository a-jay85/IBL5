---
description: ADR-0378. bin/check-bin-test-ambient-env fails a bin/test-* harness whose case can inherit an env var from whoever runs it. It has a set rule, a home rule and a shrinking baseline.
last_verified: 2026-12-27
---

# ADR-0378: Gate bin/test-* harnesses against inherited caller env vars

**Status:** Accepted
**Date:** 2026-12-27
**Deciders:** backlog#2400 plan

## Context

PR 4463 and PR 4601 each fixed a harness case that read the caller's environment, so the case passed or failed by who ran it. In PR 4463 one arm set a switch and the unset arm cleared nothing. In PR 4601 a case faked `HOME` while the caller's `IBL5_SHFMT_CACHE` stayed live. The rule proposed in [backlog#2400](https://github.com/a-jay85/IBL5-backlog/issues/2400) catches the first and misses the second, because that harness never sets the variable.

## Decision

`bin/check-bin-test-ambient-env` (Python 3, standard library) scans every top-level `bin/test-*` file and runs in the `static-guards` job of `.github/workflows/tests.yml`. It has two rules. The `set` rule flags a variable that a command sets while nothing in the file unsets, drops or exports it. The `home` rule flags a command that fakes `HOME` while the file names a `bin/` script that reads `${NAME:-$HOME...}`, unless the command names `NAME` or the file unsets or exports it at column 0. Both rules cover only names with the repo's own prefixes. Neither rule flags a command under `env -i`, a name that `bin/lib/usage-test-isolation.sh` clears for a harness that calls `usage_test_isolate` or sources `bin/lib/harness.sh`, or a name that `bin/lib/harness.sh` itself unsets.

The hits that existed when the gate landed sit in a `BASELINE` block inside the script. A baseline line that no longer matches a hit fails the gate. A trailing `# ambient-env-ok: <reason, 15+ chars>` waives one statement. A new case must clear each variable it depends on. The gate does not check a new case whose harness, rule and variable are already in the baseline.

## Alternatives Considered

Measured over 236 `bin/test-*` files on 2026-12-25.

- Fix every flagged harness in one PR. Rejected because it would edit about 50 files, some of them also edited by other open PRs, and each hit needs a judgment call.
- Scan only added lines. Rejected because it needs a base ref and misses a harness whose clearing line was deleted.
- Use every HOME-derived name, without the prefix filter. Rejected: 285 pairs in 41 files with direct references, and 1279 pairs in 53 files when following two steps of references. The chosen rule gave 35 pairs.
- Count only literal `0` or `1` values. Rejected: 25 names in 21 files, and it catches neither occurrence.
- Require a top-level `unset`, as the backlog issue proposed. Rejected: 157 names in 65 files, and it rejects the fix master already carries for PR 4463. The chosen rule gave 57 names in 37 files.

## Consequences

- Positive: both occurrences are failing fixtures in `bin/test-check-bin-test-ambient-env`.
- Positive: the gate prints how many baseline hits are left. [backlog#2877](https://github.com/a-jay85/IBL5-backlog/issues/2877) tracks them.
- Negative: the gate matches text, so quoted prose and heredoc bodies can trip it.
- Negative: a line added to the baseline by hand is caught only in review.
- Negative: a baseline line names a harness, a rule and a variable. A new unclean case that repeats all three passes until that line is deleted.
- Negative: an array entry on a later line than its opening bracket is missed.
- Negative: an arm that sets nothing and fakes nothing is not covered.

## References

- `bin/check-bin-test-ambient-env`
- `bin/test-check-bin-test-ambient-env`
- `bin/check-ambient-env-fallback`
- `.github/workflows/tests.yml`
