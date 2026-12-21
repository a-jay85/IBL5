---
description: An unattended agent is given a production-reaching credential safely by starving it to one SELECT-only MySQL user over an SSH tunnel while every privileged write happens prod-side behind a CLI guard.
last_verified: 2026-12-20
---

# ADR-0093: An autonomous agent holding a production read-only credential

**Status:** Accepted
**Date:** 2026-07-23

## Context

An autonomous `claude` agent, spawned unattended by a launchd poll on a personal Mac, must generate sim recaps from live league data — which means it must reach the **production** database. That is a materially new trust case: the Mac-local pipeline of ADR-0080 and the starved-environment sandbox of ADR-0081 both let their agent reach only a *local Docker* database, where a compromised or prompt-injected agent can do nothing that matters. Here the same topology points at production, so the question the pipeline could previously ignore — what, exactly, can this agent do with the credential it holds? — has to be answered structurally rather than by trust. The measurement of that answer (a live spike against the production grant surface) is recorded below.

## Decision

The agent is made **incapable by construction**, not trusted to behave. Four structural properties, each enforced by a named mechanism rather than a convention:

1. **The agent is credential-starved.** It receives exactly one credential — a `SELECT`-only MySQL user reached over an SSH tunnel, passed only through `MYSQL_PWD` in the agent's environment — and `--allowedTools` is limited to `Bash(mysql:*)` and `Write`. It has no Discord, no `ssh`, and no write path of any kind. Reading game data is the *whole* of what the credential can do.
2. **Every privileged action happens prod-side**, performed by CLI-guarded scripts the agent cannot invoke. `ibl5/scripts/simRecapQueue.php` drives the queue (claiming a row is an `UPDATE`, which the read-only user cannot perform at all) and `ibl5/scripts/storeSimRecap.php` writes the recap; each carries a `PHP_SAPI !== 'cli'` guard as its first executable statement and an `ibl5/scripts/.htaccess` file-scoped deny behind it. The Mac-side tick (`bin/sim-recap-tick`) reaches them only over `ssh`, composing no SQL of its own.
3. **The Mac holds exactly one credential**, injected through launchd `EnvironmentVariables` by `bin/sim-recap-cron-setup` and **never written into the repository tree** — the repo ships the generator, never a `.plist`.
4. **The agent's working directory is a per-run temp dir**, created and `trap`-cleaned each tick, so it cannot touch the checkout or persist state between runs.

## Addendum — recap alerting and second host (2026-12-20)

The Consequences section recorded zero alerting and a queue row that simply stays `pending` when the Mac sleeps or is offline. Today `.github/workflows/sim-recap.yml` is a second host that runs `bin/sim-recap-tick` on a 10-minute schedule, a failed run is parked with a cause that `SimRecap\ParkPolicy` routes to a retry, a hand-off, a wait, a backoff, or `failed`, and the tick reports park outcomes to `#admin-chat` or an ops alert channel.

## Alternatives Considered

- **A second, write-capable MySQL user on the Mac** — removes the `ssh` round-trip for queue writes. Rejected because it puts a production-writing credential on the untrusted end of the boundary, collapsing properties 1 and 2 at once.
- **Extending `ibl5/scripts/storeSimRecap.php` with queue subcommands** instead of a second script — one fewer file. Rejected: its CLI contract is frozen and pinned assertion-by-assertion by `ibl5/tests/WideUnit/Scripts/StoreSimRecapGuardTest.php`, and keeping the single privileged *writer* single-purpose is worth a second guarded entry point.
- **Sanitizing the database text (player/team/transaction strings) before it reaches the prompt** — the intuitive prompt-injection defense. Rejected because the real mitigation is structural (see Consequences): sanitizing would degrade the recap and misrepresent where the safety comes from.

## Consequences

- **Positive — the boundary was measured, not assumed.** A live spike on 2026-07-23 took the tunnel branch and recorded five probes against the production grant surface:
  - A positive read succeeded over the tunnel (`SELECT sim,start_date,end_date FROM ibl_sim_dates ORDER BY sim DESC LIMIT 1` → `720 / 2008-02-26 / 2008-03-04`).
  - The exact claim statement was **refused**: `ERROR 1142 (42000): UPDATE command denied to user 'iblhoops_select'@'localhost' for table iblhoops_ibl5.ibl_sim_summaries`.
  - A throwaway DDL was **refused**: `ERROR 1142 (42000): CREATE command denied to user 'iblhoops_select'@'localhost' ...`.
  - The granted scope over the tunnel is `GRANT SELECT ON iblhoops_ibl5.* TO iblhoops_select@localhost` (plus `USAGE`) — no write of any kind.
  - An off-tunnel direct connect to the production host on 3306 **succeeded at spike time**, as `iblhoops_select` scoped to a specific IP (a cPanel Remote-MySQL host entry), not `%`.
- **Positive / accepted boundary — the reachability path is "SSH tunnel + the operator's single management host," not "tunnel-only."** The spike's off-tunnel probe surfaced two Remote-MySQL entries. The wildcard `%` entry — open-internet reachability, the exact misconfiguration the probe guards against — was **removed** by the operator on 2026-07-23. The operator's own management-host IP entry is **retained deliberately and is non-negotiable**: the operator needs direct DB access to administer the website, and that access grants nothing beyond `SELECT` on `iblhoops_ibl5`. So the accepted boundary is honestly *the tunnel plus one operator-owned host*, not a claim that the tunnel is the only path. The agent still reaches production only via the tunnel as the SELECT-only user; the retained entry is the *operator's* path, not the agent's. **Caveat to prune:** if the operator's host IP is dynamic, churn can strand a stale `SELECT` grant on a now-unowned IP — the grant list should be pruned periodically.
- **Negative — a sleeping or offline Mac silently delays the recap.** There is no alerting, and nothing distinguishes "late" from "broken": the queue row simply stays `pending`. Accepted, because the consumer is a non-time-critical human review step and the admin viewer shows queue state on demand.
- **Negative — the prompt-injection surface is real and is not sanitized.** Player names, team names, and transaction text reach the prompt straight from the database. The mitigation is *structural*: a prompt-injected agent's maximum achievable outcome is a bad recap in a temp file, because it holds no credential able to do anything else. That is stronger than input filtering and does not degrade the output.
- **Negative — prose quality is not testable.** Every automated check in this unit verifies plumbing, format, and permissions; whether a recap is *good* is a human reading it — which is exactly why the pipeline posts recaps for review rather than publishing them.

## Addendum: agent tool flags (2026-10-20)

The Decision limited `--allowedTools` to `Bash(mysql:*)` and `Write`. That rule matches the literal command prefix. The prompt runs mysql by absolute path, so on the GitHub Actions runner every query was denied and sim 739 parked as flaky. The Mac never hit it because its user settings allow Bash.

Allowing the raw client would have broken this ADR's boundary. The mysql client runs shell commands (`system`, `\!`), writes any file (`tee`), and reads any file (`source`). On the Actions runner that reaches the runner env, secrets, ssh identity, and tunnel config.

So the agent's whole allow-list is now `Bash(<repo>/bin/sim-recap-mysql:*)`. That wrapper takes SQL only, by `-e` or stdin, plus a few output flags. It refuses every other argument and any client command in the SQL. It then runs the pinned client with `--no-defaults --skip-system-command --binary-mode --batch --local-infile=0` and fixed connection flags. `--binary-mode` turns off every client command in non-interactive input. Both flags were proved against Ubuntu's mysql-client 8.0.46, the client the workflow installs, and against the Mac's Homebrew mysql 8.4.11. Claude Code denies an env-prefixed, chained, or `$(...)` form of the wrapper command. The bare `Write` rule is gone because it matched any path, including files outside the workdir.

The tick also passes `--permission-mode acceptEdits`. That mode auto-approves Edit and Write, plus common filesystem Bash commands (`mkdir`, `touch`, `cp`, `mv`, redirects), inside the agent's temp workdir only. The agent uses it for scratch files and `payload.json`. The boundary is still the SELECT-only credential over the tunnel. These flags confine the agent on Actions only. The Mac's user settings allow bare `Bash`, so there the credential split stays the only boundary, as the Decision says. The tick also logs which tools were denied when no payload comes back.

## References

- `bin/sim-recap-tick` — the credential-starved poll driver; claim loop, agent run, `--dry-run`.
- `bin/sim-recap-prompt`, `bin/lib/sim-recap-exemplar.txt` — the prompt builder and pinned exemplar (no DB access).
- `bin/sim-recap-cron-setup` — the launchd generator that injects the one credential and ships no `.plist`.
- `bin/test-sim-recap-tick` — the harness carrying the zero-`claude`-on-empty-tick invariant.
- `ibl5/scripts/simRecapQueue.php`, `ibl5/scripts/storeSimRecap.php`, `ibl5/scripts/.htaccess` — the prod-side privileged entry points and their web deny.
- `ibl5/scripts/simRecapContext.php` — the third prod-side CLI entry point; precomputes current rosters, active injuries, and in-window trades with the same SELECT-only credential; same PHP_SAPI guard and .htaccess scoped deny.
- `ibl5/tests/WideUnit/Scripts/SimRecapQueueGuardTest.php` — source-content guard for the CLI guard, `.htaccess` scoping, and the string-cast-on-snowflakes property.
- `ibl5/tests/WideUnit/Scripts/SimRecapContextGuardTest.php` — source-content guard for simRecapContext.php's CLI guard, .htaccess scoping, and no-credential-in-argv/env properties.
- `ibl5/classes/SimRecap/SimSummaryRepository.php` — the frozen queue primitives the CLI exposes.
- `ibl5/classes/SimRecap/SimRecapContextRepository.php` — the SELECT-only repository that precomputes the context emitted by simRecapContext.php.
- `ibl5/docs/decisions/0080-mac-local-discord-bug-pipeline-cron-topology.md`, `ibl5/docs/decisions/0081-hunter-trust-split-starved-env-sandbox.md` — the prior-art topology and trust split this ADR extends to a production-reaching agent.
- `ibl5/docs/decisions/0062-all-work-in-worktrees.md`, `ibl5/docs/decisions/0046-worktrees-outside-repo.md` — why property 4's temp working dir enforces the read-only checkout, and why the generated plist points at the main checkout.
