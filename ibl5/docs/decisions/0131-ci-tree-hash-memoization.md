---
description: Heavy jobs in the two required CI contexts, plus the Visual Regression and Lighthouse PR jobs, skip when the HEAD tree over a declared input path set already passed, keyed by `bin/ci-memo` and stored in `actions/cache`.
last_verified: 2026-12-24
---

# ADR-0131: CI tree-hash memoization of heavy jobs

**Status:** Accepted
**Date:** 2026-09-18

## Context

The two required contexts `Tests and Analysis` and `E2E Tests` re-run their full job sets on every push and every rebase. Many rebases move master only in paths no memoized job reads. `dorny/paths-filter` narrows by the diff against base, and a diff cannot express "this exact content already passed". Branch protection is `strict: true`, so a PR that falls behind must rebase and re-run before it can merge. Most of the repeated cost lands there.

`bin/website-affecting` was considered as a host. It answers "does this diff affect rendering?" from a changed-file list on stdin. The memo needs the digest of a tree over a declared path set, which is a different input and a different question, so it gets its own script.

## Decision

Memoize by content. The key is `(scope, digest of the HEAD tree over a declared input path set)`. `bin/ci-memo key <scope>` reads HEAD into a throwaway index, lists every tracked file the manifest matches with `git ls-files -s` (mode, blob SHA, path), sorts it under `LC_ALL=C`, prefixes a `ci-memo/v1` format line and the scope, and pipes the result through `git hash-object --stdin`. The cache key is `ci-memo-<scope>-v1-<digest>`. `git ls-tree` was the first choice, but it matches pathspecs by literal prefix only and rejects `:(glob)` magic, so the throwaway index is what makes glob entries work while still reading only HEAD.

On a `pull_request` run HEAD is the PR-into-base merge commit, so master's side of the tree is inside the digest. A master move inside the input set changes the key. A master move outside it does not.

Input sets are static manifests at `.github/ci-memo/tests.paths` and `.github/ci-memo/e2e.paths`, one git pathspec per line. Each is a superset of the change detection for the jobs it covers. The tests manifest widens the dorny globs to whole directories and adds all of `.github` and `ibl5/tests`. The e2e manifest takes all of `ibl5` and `.github` minus docs and markdown, the Docker runtime, and every `bin/` script the e2e jobs call, because `bin/website-affecting` treats almost everything outside its deny set as website-side. Every non-exclude pathspec must match at least one file at HEAD or the script exits 3. That guard stops a renamed input from silently dropping out of the key.

The e2e key also folds the registry manifest of `ghcr.io/a-jay85/ibl5/php-apache:latest`, read with `docker manifest inspect` (metadata only, no pull). That tag is rebuilt by master merges the PR never touched. When the manifest cannot be read the script prints empty `hash=` and `key=`, so neither lookup nor save fires. The plan for this change specified a different shape: fold the literal `DIGEST_UNAVAILABLE` into the key so the run misses. That was rejected during the Phase 5.5 plan-fidelity review of PR #2310. A miss still reaches the gate, which then saved a memo under the `DIGEST_UNAVAILABLE` key, so the next unreadable-manifest run hit even though `php-apache:latest` may have been rebuilt in between. The empty key is what actually disables both halves. `bin/test-ci-memo --case gate-topology` asserts the workflow-side guard in both directions.

A `ci-memo-check` job in each workflow computes the key, restores the sentinel with `actions/cache/restore`, and publishes `hit`. Every heavy job carries `ci-memo-check` in `needs:` and `needs.ci-memo-check.outputs.hit != 'true'` in `if:`. The aggregator `gate` job saves the sentinel after its existing `exit 1` step, only when no need failed or was cancelled, the key is non-empty, and the run was a miss. The save step is `continue-on-error: true`.

Memoization is PR-only. Push runs, re-runs (`run_attempt > 1`), and dispatches set `CI_MEMO_BYPASS`, which empties the key so neither lookup nor save fires. For e2e, a `labeled` event bypasses too, so the `update-baselines` label always forces a real run. The Visual Regression job (`e2e`) is never memo-gated because it publishes the per-SHA gallery and regenerates baselines.

## Alternatives Considered

- **Key on the PR diff or `git patch-id`.** Rejected because: two runs with the same patch can sit on different masters, so a hit would skip tests whose environment changed underneath them.
- **Hash the whole repo tree.** Rejected because: any master move would evict every memo, so it would almost never hit.
- **A GitHub merge queue.** Rejected because: it is unavailable for this account.
- **Memoize master pushes too.** Rejected because: a squash merge lands the tree the PR already passed, so every master push would hit and skip `update-baselines`.

## Consequences

- Positive: `Tests and Analysis` finishes in the time of the memo check plus the small unmemoized jobs when a rebase moves master only outside the tests input set. `E2E Tests` saves the shard, mutator, and API-E2E runner time on a hit while Visual Regression still runs.
- Positive: every failure direction falls toward a real run. A broken key step fails `ci-memo-check`, which sits in both gates' `needs:`, so it reds the required context. An unreadable image manifest or a cache-service error only costs a real run.
- Positive: the downstream-consumer invariant holds. A job that needs a memo-gated job carries the same memo clause, so nothing runs against a missing artifact. `bin/test-ci-memo --case gate-topology` asserts this over both workflow files.
- Positive: the two scopes are independent. A file in `bin` that no e2e job reads moves the tests key and leaves the e2e key alone, so a tests-side failure never forces the e2e suite to re-run.
- Negative: the manifests are a second list to keep in step with the dorny filters. `bin/test-ci-memo --case manifest-coverage` fails when a memoized dorny glob matches a file the manifest does not.
- Negative: a job whose outcome depends on a file outside its manifest can be skipped wrongly. Over-inclusion is the safe direction, so widen the manifest when in doubt.

## Revisiting

The key carries a `-v1-` segment and the digest stream starts with `ci-memo/v1`. Any change to what the hash covers bumps both to `v2`, which invalidates every stored memo in one edit. That is also the emergency lever if a manifest turns out to be incomplete.

## References

- `bin/ci-memo` for the key, record, and report logic.
- `bin/test-ci-memo` for the harness, including the topology and coverage cases.
- `.github/ci-memo/tests.paths` and `.github/ci-memo/e2e.paths` for the input sets.
- `.github/workflows/tests.yml` and `.github/workflows/e2e-tests.yml`, the `ci-memo-check` and `gate` jobs.

## Addendum (2026-09-19): Visual Regression and the Lighthouse PR audit are memo-gated

The Decision above says the Visual Regression job (`e2e`) is never memo-gated. That sentence is reversed as of 2026-09-19. The reasoning that a hit means the identical tree already passed the whole `E2E Tests` context applies to the gallery too: re-rendering identical pages produces an identical gallery and identical Lighthouse scores.

What changed:

- `e2e` (Visual Regression) in `.github/workflows/e2e-tests.yml` now lists `ci-memo-check` in `needs`, and its condition reads `(src == 'true' && hit != 'true') || baseline == 'true'`. The memo skip applies only through the `src` arm. The `baseline` arm (the `update-baselines` label) is unchanged, and a `labeled` event computes an empty key in any case.
- `.github/workflows/lighthouse.yml` (example) gained its own `ci-memo-check` job under the scope `lighthouse`. It reuses `.github/ci-memo/e2e.paths` through `--manifest`, and the digest folds `job=lighthouse`, so the key never collides with the e2e key. `bin/ci-memo` folds the php-apache image digest for this scope as well, since `lighthouse-setup` boots the same image. The memo is saved at the end of the `lighthouse` job, guarded on the audit step's `conclusion == 'success'` and on a non-empty hash. A failed audit never saves.

Accepted consequences:

- On a Visual Regression hit the per-SHA `visual-review` gallery is absent for that SHA and the sticky VR comment keeps pointing at the prior SHA's gallery.
- On a Lighthouse hit the prior sticky `lighthouse-comment` stays in place.
- The Lighthouse key does not fold the master baseline artifact. That artifact changes on master pushes, and identical tree content yields identical page performance whatever baseline it is diffed against. Lighthouse is not a required context, so a stale delta blocks nothing.
- The `gate` job is unchanged. A `skipped` `e2e` is neither `failure` nor `cancelled`, and `MEMO_WRITE` still refuses to re-save on a hit.

Unchanged from the Decision: PR-only scope, the bypass on re-runs, pushes, dispatches and `labeled` events, the empty key on an unreadable image manifest, and the rejection of `DIGEST_UNAVAILABLE` as a key input.

Guarded by `bin/test-ci-memo`: case `lighthouse-scope-fold`, gate-topology assertions 6 through 8, case `gate-topology-mutants`, and `manifest-coverage[vr]` / `manifest-coverage[lighthouse]`.

## Addendum (2026-10-08): the tests memo is the only PR skip gate

ADR-0186 removes the path-filter clause from every test and analysis job in `.github/workflows/tests.yml`, so on a memo miss those jobs always run. A skipped need still counts as clean in `MEMO_WRITE`, but no miss-run can skip `test` or `harness-tests` any more. The tests key now carries `--extra gating=memo-only`, which retires memos stored under the old gating. The e2e and lighthouse scopes are unchanged. Guarded by `bin/test-ci-memo` gate-topology assertion 7 and case `memo-only-salt`.

## Addendum 2026-12-14: a memo hit runs Visual Regression when human-signoff would reuse no gallery

A memo hit skips Visual Regression, so its head has no gallery. Human-signoff then reuses an earlier same-PR gallery only when the compare is ahead or identical and no UI or memo-covered file changed. A rebase makes the compare diverged, and the PR got `vr-missing` ([backlog#2442](https://github.com/a-jay85/IBL5-backlog/issues/2442), PR #4717).

`ci-memo-check` now runs `bin/lib/ui-change-classifier.sh --vr-needed` on a hit. The `e2e` job runs whenever that step does not print `false`.

The step and human-signoff share `_ui_memo_reuse_source`, so both sides apply one acceptance test. Human-signoff keeps rejecting diverged compares.

Every error runs Visual Regression. Non-website diffs keep the skip. The other E2E jobs keep the memo skip.

## Addendum 2026-12-24: the tests key covers what the shell harnesses read

`bin/test-*` harnesses read tracked files outside the tests key, so a change to one of those files could hit the memo and skip the harness ([backlog#2539](https://github.com/a-jay85/IBL5-backlog/issues/2539)). `bin/test-postplan-arm-conditions` imports `tools/postplan-harness`, and one file of that harness package was in the key.

`.github/ci-memo/tests.paths` now lists `ibl5`, `tools`, `engine` and `docker` whole, plus the root files the scripts read. `ibl5/coverage-baseline.json` stays out, because CI commits it to master on its own. The coverage regression step in the `test` job reads it, so a PR that hand-edits only that file still gets a memo hit, as it did before. The wider key also costs hits. Of 903 master commits in 30 days, 166 touched only files outside the old key and 99 touch only files outside the new one.

`bin/test-ci-memo` case `harness-reads` fails when a script under `bin/` or `ibl5/bin/` names an uncovered tracked path through a variable that holds the live repo root. A new read needs an edit under one of those directories, which are in the key, so the guard always runs on the change that adds it.

The guard cannot trace a bare relative read after a `cd` to the repo root, a whole-tree listing such as `git ls-files`, or a path built inside Python or awk. It also cannot see a file that first appears at a path a script already names, because adding that file alone leaves the key unchanged. After this widening those reads can miss only `.archive/`, the coverage snapshot and the few root files that `tests.paths` leaves out.
