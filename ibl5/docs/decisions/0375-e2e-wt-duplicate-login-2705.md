---
description: bin/e2e-wt removes other accounts that hold the test username before it writes its own, and bin/test-e2e-wt checks this against a real MariaDB container.
last_verified: 2026-12-24
---
> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0375: Give the worktree E2E username one account and test it on MariaDB

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** post-plan harness (auto-draft)

## Context

Two scripts write a login user into a worktree's database. `bin/wt-up` with `--seed` inserts the `DEV_AUTO_LOGIN` name under `wt-dev@example.com`, with a dummy hash that matches no password. `bin/e2e-wt` inserts the `IBL_TEST_USER` name under `e2e-test@example.com`, with a working password. The `auth_users` table is unique on `email` only, so when both settings held the same name the table kept two rows for it. Form login then failed, and local Playwright runs could not sign in (backlog issue 2705).

`bin/adr-check` flagged `bin/test-e2e-wt` as a new `bin/` script of at least 50 lines. That script tests the fix described here.

## Decision

`bin/e2e-wt` owns the test username in a worktree database. Before its upsert, it deletes every `auth_users` row that has the test username and a different email. The upsert also resets `status`, `verified` and `roles_mask`, so a stale `e2e-test@example.com` row becomes usable again.

`bin/test-e2e-wt` runs the real `bin/e2e-wt` against a throwaway MariaDB container that holds the `auth_users` table from the baseline schema. A `docker` stub sends the script's PHP to the host, and a `bunx` stub replaces Playwright. The test covers four starting states: no row, the dev row only, the E2E row only, and both. Each case checks that one usable row holds the name, that the password matches, and that another user's row is unchanged. `.github/workflows/harness-legs.txt` runs the test in CI, where missing Docker or `mysqli` is a failure. On a developer machine the test skips when either is missing.

## Alternatives Considered

- **Add a unique key on `username`.** Rejected because: it needs a migration on the production table to fix a clash between two local scripts, and the seed scripts would still need to agree on one row.
- **Use one email in both scripts.** Rejected because: worktree databases that already hold both rows would stay broken until someone reseeded them. The delete repairs them on the next run.
- **Require different names.** Each developer would set `DEV_AUTO_LOGIN` and `IBL_TEST_USER` to different values. Rejected because: people would have to keep the two apart by hand, and a mistake shows up only as a failed login.
- **Test with a fake database.** Rejected because: the fault comes from how the real unique key treats two emails, and a fake would have to copy that behavior.

## Consequences

- Positive: `bin/e2e-wt` repairs a database that already holds both rows, with no reseed.
- Positive: a change that brings back the second row fails CI.
- Neutral: when the names match, the dev row is deleted. The `_auto_login=1` cookie looks the user up by username, so it finds the E2E row.
- Negative: running `bin/wt-up` with `--seed` on the same database after `bin/e2e-wt` can add the dev row again. Form login can then fail until the next `bin/e2e-wt` run.
- Negative: the test starts a database container, so it is slower than a stub-only test and needs Docker and PHP with `mysqli`.
- Negative: the test reads `auth_users` from the baseline schema, so a later migration that changes the table is not covered.

## References

- `bin/e2e-wt`: the delete and the upsert.
- `bin/test-e2e-wt`: the four cases.
- `bin/wt-up`: inserts the dev login user.
- `bin/lib/harness.sh`: the shared test helpers.
- `.github/workflows/harness-legs.txt`: runs the test in CI.
- `ibl5/migrations/000_baseline_schema.sql`: the `auth_users` definition.
- `ibl5/classes/Auth/DevAutoLogin.php`: looks up the auto-login user by username.
