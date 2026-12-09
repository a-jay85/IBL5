---
description: A gate fails CI when a bin script that defines send_dm sets a failure status it later exits with and sends no DM on that path.
last_verified: 2026-12-03
---

# ADR-0319: Failure statuses must send a DM

**Status:** Accepted
**Date:** 2026-12-03
**Deciders:** Repo owner (backlog#1642)

## Context

Backlog#1642 reports a script that recorded a failure and told nobody. The one live site is the `STATUS=1` assignment in `bin/db-backups-pull`. At commit `fa251cf6` the script exited with that status after a corrupt dump, and its only later DMs sat in staleness blocks. The fixed script sends the DM, and case (f) in `bin/test-db-backups-pull` pins that behaviour.

## Decision

`bin/check-failure-path-send-dm` scans every tracked shell file under `bin/` that defines `send_dm`. It flags a variable that gets a nonzero integer literal and is later passed to `exit "$VAR"`. A site passes when a `send_dm` call runs after the assignment in the same block segment, or under a later `if`, `elif` or `&&` guard that tests the variable for a nonzero value. A segment call counts only when it is not reached through `||` or `&&`. A guard counts only when it tests for failure, such as `-ne 0`, `-gt 0` or `(( VAR ))`. A guard with a zero test such as `-eq 0`, `== 0` or `(( !VAR ))`, or with a `!` negation, runs on success, so it does not count. A block segment is the innermost `if` branch, loop body, case arm, `{ }` group or the top level. A reviewer can accept one line with a trailing `# dm-ok:` comment that carries a reason of 15 or more characters. The gate fails closed: a structure its parser cannot read in an in-scope file prints a `cannot parse:` finding. It skips `bin/test-*` files and `fixtures/` directories. The `static-guards` job in `.github/workflows/tests.yml` runs `bin/test-check-failure-path-send-dm` and then the whole-tree scan.

Six scripts define `send_dm` today. One live site is enough to add the gate because it is cheap and additive. It protects the next script that copies the corrupt-dump shape.

## Alternatives Considered

- **The issue's literal "same block" rule.** The DM must sit in the block that sets the status. Rejected because it fails the fixed code, whose DM sits after the loop.
- **Any later `send_dm` in the file.** Rejected because it passes the `fa251cf6` bug, whose staleness DMs come after the assignment.
- **Any `exit 1` needs a DM.** Rejected because it fires on the preflight exits in `bin/events-review` and on the trap-based DMs in `bin/finding-class-scan`.
- **Extend `bin/check-exit-code-handling`.** Rejected because that gate reads added diff lines one at a time and has no block model.

## Consequences

- Positive: a new failure status in a `send_dm` script cannot ship silent through CI without a written reason.
- Positive: the scan covers the whole tree, so a refactor that moves an old DM away also fails.
- Negative: the repo now maintains a small block-aware shell parser written in awk. New shell syntax in an in-scope script can need a parser fix.
- Negative: the gate reads only literal nonzero assignments. A status copied from `$?` or from another variable is out of its reach.

## References

- `bin/check-failure-path-send-dm`
- `bin/test-check-failure-path-send-dm`
- `bin/db-backups-pull`
- `bin/test-db-backups-pull`
- `.github/workflows/tests.yml`
- `ibl5/docs/decisions/0258-exit-code-handling-gate.md`
