---
description: The production deploy key lives in the production-deploy GitHub environment, and the deploy rehearsal uses its own key that prod ties to one forced command.
last_verified: 2026-12-17
---

# ADR-0359: Keep the production deploy key behind a `production-deploy` environment

**Status:** Accepted
**Date:** 2026-12-17

## Context

Every branch in this repository can read a repository-wide Actions secret. The deploy key `PRIVATE_KEY` was one, so a workflow edit on any branch could log in to the production host with a full shell. ADR-0154 already names a GitHub environment as the way to limit which branches can read a secret. The deploy rehearsal needs a prod login on pull requests, so the key could not move without a second, weaker key for that job.

## Decision

Only `PRIVATE_KEY` moves into the `production-deploy` environment. The environment admits the `master` and `production` branches and nothing else. Six jobs that read the key declare the environment, and `bin/check-composite-contracts` fails a workflow job that reads it without doing so.

Four secrets stay repository-wide:

- `HOST`, `PORT` and `USERNAME` identify the server and the login. They grant nothing without a key, and the rehearsal and sim recap jobs need them on other branches.
- `SIM_RECAP_SSH_KEY` is already tied to a forced command by `bin/sim-recap-ssh-gate`, and `sim-recap.yml` must run on events that the environment would refuse.

The deploy rehearsal logs in with `REHEARSAL_SSH_KEY`. The `authorized_keys` line on prod ties that key to `bin/rehearsal-ssh-gate`, which runs one exact command and allows no terminal, forwarding or agent. The cached prod dump is encrypted with a key derived from `REHEARSAL_SSH_KEY`, and its cache keys carry `-v2-`. A cache entry that does not decrypt counts as no cached dump.

## Alternatives Considered

- **A restricted unix user for the rehearsal.** Rejected because the shared host gives one account.
- **`pull_request_target`.** Rejected because it runs fork code with base repository secrets.
- **A separate cache encryption secret.** Rejected because the same jobs could read it, and it adds an owner step.
- **Pinning the dump script's hash in the gate.** Rejected because every dump edit would fail until prod caught up.

## Consequences

- ADR-0059 changes. Under the rehearsal key, prod runs its own deployed copy of `bin/rehearsal-prod-dump`. A pull request's edit to that script runs only against the CI copy of the database. A fault that shows only on the prod server appears after the production deploy.
- Every run of the six jobs records a GitHub deployment.
- Until the owner finishes the setup, the rehearsal falls back to `PRIVATE_KEY` when `REHEARSAL_SSH_KEY` is unset. `bin/check-composite-contracts` prints a `WARN (K1)` line for each fallback. Step 11 of the deploy-key section in `ibl5/docs/OPERATIONS_RUNBOOK.md` removes them.
- `CI_PAT` stays readable by every branch. If it can push to `master` or `production`, or administer the repository, it can get around the environment. This ADR does not change it.

## References

- `bin/rehearsal-ssh-gate`
- `bin/check-composite-contracts`
- `bin/rehearsal-clone-fallback`
- `.github/workflows/deploy-rehearsal.yml`
- ADR-0059, ADR-0154 and ADR-0224
