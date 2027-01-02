---
description: Feature PRs (conventional-commit `feat:`) cannot merge until a human applies the `human-approved` label — a required CI check, not a convention, blocks auto-merge.
last_verified: 2027-01-01
---

# ADR-0062: Human sign-off gate for feature PRs

**Status:** Accepted
**Date:** 2026-06-14
**Deciders:** a-jay85

## Context

The automouse autonomous pipeline (`bin/automouse/run` → `/post-plan` Phase 6.5) arms `gh pr merge --squash --auto`, and master's branch protection requires only two status checks and **zero reviews** (no `CODEOWNERS`). So whole user-facing features merged unattended overnight (#1073 Trade Block, #1074 Watchlist, #1075 Big Board, #1076 counter-offer; #1067 was rolled back separately by #1070), with no chance for a human to inspect UX before it shipped. The prior attempt, #1072, added `auto_postplan: false` and a manual-UI verification step to the `/plan` docs — but that was inert: the automouse path never reads plan frontmatter, and GitHub had no required check to block on, so `--auto` completed regardless. A convention an LLM is asked to honour is not a gate.

## Decision

Feature PRs require explicit human sign-off, enforced mechanically by a **required status check**, not by convention. The workflow `.github/workflows/human-signoff.yml` classifies a PR as a feature by its conventional-commit title (`^feat(scope)?!?:`) and fails (red) until a human applies the `human-approved` label in the GitHub UI; non-feature work (`fix`/`refactor`/`chore`/`ci`/`docs`/`revert`) passes automatically so the automouse pipeline can still auto-merge maintenance. The check is added to master's required contexts, so a queued `--auto` merge never completes while it is red. **This required check is the deterministic block** — it holds regardless of what the autonomous flow does, because the merge is gated by GitHub, not by anyone's discipline.

The automouse bot runs as the repo owner with the owner's `gh` credentials, so GitHub cannot tell a bot merge from a human one. **Defense-in-depth lives in the post-plan layer and is deterministic:** `/post-plan` Phase 6.5 condition (8) is a literal PR-title grep (`^feat(scope)?!?:`) that refuses to *arm* `gh pr merge --auto` on a feature PR in the first place — so the bot never queues a `feat:` merge, and there is no arm-then-strip race to lose. The remaining safeguard against the bot self-applying the `human-approved` label is that the post-plan flow does not apply it (verified by inspection). Layer A (the required check) blocks the merge regardless. (This replaced an earlier runtime-strip mechanism — see **Update** below.)

## Alternatives Considered

- **`CODEOWNERS` + required reviews** — require a human approving review. Rejected because: single-maintainer repo; the bot authors PRs as the owner and GitHub forbids self-approval, so it would permanently block *all* automerge (including maintenance), not just features.
- **Keep the `/plan` doc convention (#1072), maybe extend it** — frontmatter `auto_postplan: false` + manual-UI prose. Rejected because: proven inert — the automouse path never reads it and no required check enforces it; it is the exact failure this ADR corrects.
- **Path-based classifier (gate only UI-touching PRs)** — fire on `*.tpl`/`design/`/`*.css`/View paths. Rejected because: path globs are more fragile than titles and need maintenance as the tree moves; "all features need sign-off" is the fail-closed default the owner chose.
- **`enforce_admins: true` to close the `--admin` bypass** — make even admins satisfy required checks. Rejected because: `bin/merge-master-to-prod` and CI baseline auto-commits push directly to master and would break; the residual `gh pr merge --admin` path is not used by the automouse flow and is documented instead.

## Consequences

- Positive: deterministic, GitHub-enforced block — a feature PR cannot merge unattended; the six PRs that motivated this (#1067/#1069/#1073/#1074/#1075/#1076 are all `feat:`-titled) would all have been held.
- Positive: maintenance work (`fix`/`refactor`/`chore`/`ci`/`docs`/`revert`) still auto-merges, so the automouse pipeline keeps its throughput on low-risk changes.
- Negative: the automouse pipeline can no longer ship *any* new feature without a human applying the label the next morning — a deliberate throughput cost for UX-bearing changes.
- Negative / residual: `gh pr merge --admin` would bypass the required check (admin override, since `enforce_admins: false` is kept for the direct-push paths). It is closed only by the fact the automouse flow does not use `--admin`, not by GitHub — a known, documented gap, not a guarantee. Likewise the title classifier can be dodged by editing a `feat:` PR's title; titles are the team contract (post-plan enforces conventional commits), so this is accepted, not defended.

## Update (2026-06-20, PR #1137)

The originally-shipped **Layer B** was a runtime strip: `bin/automouse/run`'s `neutralize_feat_signoff()` stripped `--auto` arming and any `human-approved` label from bot-authored `feat:` PRs *after* each post-plan run. Because post-plan arms `--auto` then watches CI to completion before returning to `automouse-run`, that cleanup ran too late to beat a label applied mid-watch — best-effort, not deterministic. PR #1137 **removed `neutralize_feat_signoff()`** and replaced the arm-then-strip pattern with the upstream deterministic refusal now described in the Decision (Phase 6.5 condition (8)): post-plan never arms a `feat:` PR, so nothing needs stripping. Layer A — this ADR's core decision, the required `human-signoff` check — is unchanged. The same refactor moved the general merge-hold lever from the inert `auto_postplan: false` plan-frontmatter key to `auto_merge: false`, read deterministically at Phase 6.5 condition (7).

## Update (2026-10-19): approval is pinned to the PR diff

The `human-approved` label now covers one specific PR diff. Before this change the label survived every later push, so commits a maintainer never saw inherited the approval.

- **Fingerprint.** The gate job checks out the PR head, deepens the history for a `feat:` PR holding the label, and computes `git patch-id --verbatim` over `git diff --binary origin/<base>...HEAD` (the merge-base diff). The function is `hs_diff_fingerprint` in `bin/lib/human-signoff-classifier.sh`. `--verbatim` keeps whitespace-only edits visible, matching `diff_patch_id()` in `tools/postplan-harness/harness/fidelity.py`.
- **Record.** A `labeled` event for `human-approved` is the approval. The gate passes, and the `human-approved-fingerprint` job posts a `github-actions[bot]` comment whose first line is `<!-- hs-approved-diff: <id> -->`.
- **Compare.** Every other event on a `feat:` PR holding the label recomputes the id and compares it with the newest marker written by `github-actions[bot]`. Markers from any other author are ignored. A clean rebase keeps the id, so the pipeline's frequent rebases keep the approval.
- **Drop.** A mismatch, a missing record, or any read or compute error reds the required check in the same run, so auto-merge cannot complete in the gap. The write job then posts a comment with a `revoked` marker and the reason, and removes the label.
- **Missing record drops.** A cancelled or failed `labeled` run leaves no record. Treating that as unchanged would let a later real diff change inherit the approval, so it drops instead. Zero open PRs carried the label when this shipped, so no approval was lost.
- **Conservative edge.** patch-id hashes hunk context. An upstream edit inside the three context lines of a PR hunk changes the id after a clean rebase and drops the label. The maintainer re-applies it.
- **Residual.** A same-repo PR can still edit this workflow or the classifier it sources, as before this change. The bot-author filter stops outside commenters from forging a record.

## Update (2026-11-02): an approving run survives a racing push

On PR [#3685](https://github.com/a-jay85/IBL5/pull/3685) the label was applied at 22:58:17Z. An update-branch merge pushed six seconds later. Its synchronize run shared the PR's concurrency group, so it cancelled the approving `labeled` run before the record was posted. It then found no record and removed the label, although the diff fingerprint was unchanged.

- **Per-run approving group.** A `labeled` event for `human-approved` runs in the group `human-signoff-<PR>-approve-<run_id>`. A later push cannot cancel it, and it cannot cancel a later push. The skip predicate and the per-run skip group (ADR-0145, ADR-0210) are unchanged.
- **Bounded wait before a missing drop.** A run that would drop `missing` reads the PR's issue events. When the newest `human-approved` label event is at or after the newest github-actions[bot] marker, it re-reads comments 20 times, 15 seconds apart. A matching bot record keeps the label. A record with another fingerprint drops `mismatch`. A newer revoke or the end of the wait drops `missing`. An events or comments read error drops `error`.
- **Write-time ordering guard.** The approving run captures its own label event time. Its write job skips the record when the label is gone, when a newer `human-approved` label event exists, or when a bot revoke is at or after that time. A skipped record leaves the next run with nothing to match, so it drops. The head SHA in the record is for audit only, because an update-branch merge moves the head without changing the diff.
- **Job timeouts.** The gate job has `timeout-minutes: 20` and the write job has 5. A run that times out publishes no verdict, so it writes nothing and cannot keep the label.

Keeping the label still requires the current fingerprint to equal a record written by github-actions[bot]. A recent label event never counts as approval on its own. `bin/test-human-signoff-classifier` pins each case, including the PR #3685 sequence.

## Update (2026-11-08): the wait also covers a stale mismatch record

A human who removes `human-approved` leaves no revoked marker, so an older bot record stays the newest marker. When the label is reapplied and a racing push cancels the approving run, the synchronize run used to drop `mismatch` against that stale record at once. The eval step now runs the same bounded wait for a `mismatch` drop whenever the approving label event is at or after the newest bot marker. Only a bot record whose fingerprint matches the current diff keeps the label. A mismatch whose record is newer than the label still drops without waiting. Tracked in a-jay85/IBL5-backlog#1781.

## Lineage

Relates to (does not supersede) ADR-0017 (`0017-dependabot-full-ci-and-auto-merge.md`), which established auto-merge for dependabot PRs — that path is gated separately on `dependabot[bot]` authorship and is unaffected. This ADR corrects the gap left by #1072, which is retained only as the de-facto first attempt.

## References

- `.github/workflows/human-signoff.yml` — Layer A, the required status check.
- `bin/automouse/run` — formerly held Layer B (`neutralize_feat_signoff`), removed by PR #1137; the `feat:` block now lives upstream in post-plan Phase 6.5 condition (8) (see Update).
- `.claude/skills/post-plan/SKILL.md` — Phase 6.5 arms `gh pr merge --auto` (the behaviour this gate constrains).
- `.claude/rules/automouse-workflow.md` — automouse pipeline overview.
- `bin/lib/human-signoff-classifier.sh`: the classifier and the diff-pinned approval functions, sourced by the workflow and by `bin/test-human-signoff-classifier`.

## Update 2026-11-10: owner approval clears post-plan condition (7)

The diff fingerprint now covers changed lines only (`git diff -U0`). A clean rebase that
moves only the lines around a change keeps the fingerprint, so the label stays. Records
taken with the old `-U3` form no longer match. Each such PR drops its label once and needs
the owner to approve it again.

The workflow records and drops fingerprints for any PR that carries `human-approved`, UI or
not. A drop on a non-UI PR removes the label and posts the revoke marker, but the check
stays green, because a non-UI PR needs no sign-off to merge.

Post-plan condition (7) holds a PR whose plan says `auto_merge: false`. It now clears only
when `hs_approval_state` in `bin/lib/human-signoff-classifier.sh` returns `match`: the label
is on the PR and the latest github-actions[bot] record equals the current fingerprint.
The harness, `bin/lib/pr-armable.sh` and `bin/pr-triage` all call that one function.

## Update 2026-11-13: Dependabot dev-dependency patch bumps skip the ui-paths hold

A Dependabot PR that only raises patch numbers in the `devDependencies` of `ibl5/package.json` no longer holds as `ui-paths`. `ui_dev_patch_exempt` in `bin/lib/ui-change-classifier.sh` sets the exemption flag when all of these hold:

- The PR author in the event payload is `dependabot[bot]`.
- The changed files are `ibl5/package.json`, with or without `ibl5/bun.lock`. Any other file, `ibl5/bun.lockb` (example) included, keeps the hold.
- jq compares the base checkout's `ibl5/package.json` with the head's. Only version strings inside `devDependencies` differ. Each one keeps its major number, minor number, and `^` or `~` prefix, and raises its patch number. A value outside that three-number form, such as `5`, keeps the hold.
- No bumped package belongs to the gallery toolchain: `pixelmatch`, `pngjs`, or any name that contains `playwright`.
- Each changed line of `ibl5/bun.lock` is either a workspace `devDependencies` line that matches its own side's `ibl5/package.json`, or a registry entry. A registry entry has a plain `name@version`, an empty registry field, only semver-range specifiers in its dependency maps (a `github:` URL, a GitHub shorthand like `evil/evil`, or a path like `../evil` holds), a sha512 integrity, and a key that names the same package.

The flag skips only the `ui-paths` verdict. The VR gallery check still runs, so a changed or new cell holds as `ui-vr` and a missing gallery holds as `vr-missing`. Any read, parse, or diff failure keeps the hold.

Install scripts. The VR job runs `bun install` with no `trustedDependencies` key and no `--ignore-scripts` flag, so bun runs the install scripts of packages on its default trusted list. A toolchain bump holds because that code measures the gallery. Every other script comes from the npm registry under a sha512 integrity: the same bytes a merge installs. An owner who reads a version-string diff would not catch a hostile published version either.

The workflow passes the two checkout roots as `UI_BASE_DIR` and `UI_HEAD_DIR`. The classifier reads the head tree as data and runs nothing from it. Post-plan arming condition (8) calls the `--paths` CLI, which has no exemption. The cases live in `bin/test-human-signoff-classifier` under the `dp_` prefix.

## Addendum 2026-11-13: memo-hit gallery fallback

An E2E memo hit skips Visual Regression, so the head SHA has no `vr-gallery-json-*` artifact and the gate held such PRs as `vr-missing`. The gate now reuses the gallery of an earlier run from the same PR when all of these hold:

- The head run's jobs show `E2E Memo Check` success, `Visual Regression` skipped and `E2E Tests` success. This shape only triggers the fallback. It proves nothing on its own.
- The source run is a completed, successful `pull_request` run of `e2e-tests.yml` for the same PR number, or for the same head repository and branch.
- The source run still has an unexpired gallery artifact for its own head SHA.
- The compare API reports the head as `ahead` of or `identical` to the source SHA, with fewer than 300 changed files.
- No changed file, old rename paths included, matches `UI_PATH_RE` or the base-ref `.github/ci-memo/e2e.paths` list.
- The PR does not edit `bin/ci-memo` or `.github/ci-memo/`.

Any failed condition keeps `vr-missing`. The gate reads only GitHub API data and base-ref files. It never reads the memo log line or the cached sentinel, because PR-head code writes both.

The gate checks file equality between two head commits and does not recompute the memo key. The key also covers the merge commit and the php-apache image digest, which the gate cannot read. Two gaps remain. If master changes between the two runs and the PR does not merge it, the reused gallery predates those master changes. The image digest can drift between the runs. Both affect only the comparison baseline, and both need either a forged memo hit, which the `bin/ci-memo` rule blocks, or a master change that an honest memo would treat as a miss.

## Update (2026-11-14): Dependabot composer patch and minor bumps skip the path hold

The owner decided that a Dependabot composer patch or minor bump needs no sign-off. A Dependabot PR that changes only `ibl5/composer.lock`, or that file and `ibl5/composer.json`, no longer holds as `ui-paths` when every changed package passes the checks below. Major bumps still hold.

`ui_composer_exempt` in `bin/lib/ui-change-classifier.sh` makes the call. It reads the PR author and compares the base and head files that `.github/workflows/human-signoff.yml` checks out. It passes only when all of these hold:

- The author is `dependabot[bot]` and the diff touches no other path.
- The lock keeps the same package names in `packages` and in `packages-dev`.
- Each changed package moves to a strictly higher `N.N.N` version with the same major. A `0.x` package also keeps its minor. A two-part tag such as `0.2` reads as `0.2.0`, because the real lock in PR #3848 bumped `sanmai/di-container` from `0.2` to `0.2.2`.
- No changed package has a `composer-` type, so `composer install` in the VR job runs no plugin. Its source and dist hosts stay the same.
- The other top-level lock keys stay equal. `content-hash` may change only when `composer.json` changes.
- A `composer.json` change edits only package constraints in `require` and `require-dev`, in the shapes `^a.b.c`, `^a.b`, `~a.b.c` and `a.b.c`. Platform keys such as `php` and `ext-*` stay equal.

The classifier judges a grouped PR per member, so one major member holds the whole group. A missing file, a symlink, a parse error, or any other shape holds. The PR still waits for its VR gallery and holds as `ui-vr` or `vr-missing` as before. Post-plan arming condition (8) runs the `--paths` CLI, which still lists both composer files as UI. Human PRs that touch either file still hold.

## Update 2026-11-16: a non-UI PR labeled before the fingerprint rollout drops its label once

[#3858](https://github.com/a-jay85/IBL5/pull/3858) made the workflow record and drop fingerprints for non-UI PRs too. A non-UI PR that already carried `human-approved` when that change landed had no recorded fingerprint. On its next event, `hs_eval_approval` in `bin/lib/human-signoff-classifier.sh` finds no record and removes the label once. The check stays green, because a non-UI PR needs no sign-off to merge. If post-plan condition (7) still holds that PR, the owner applies the label again and the workflow records a fresh fingerprint.

The classifier keeps this one-time drop. Skipping it for a PR with no record would add an rc-0 path that never passes `hs_pr_cleared`, and the header of `hs_eval_approval` allows only tightening on its rc-0 paths. No open PR carried the label on 2026-11-10, so the drop had no live case.

## Update 2026-11-21: the gate runs from workflow_run and reports a commit status

Until this update `human-signoff.yml` ran on `pull_request`. GitHub runs the PR's own copy of a `pull_request` workflow, so a PR could edit the gate file and turn its own `human-signoff` check green ([backlog#1798](https://github.com/a-jay85/IBL5-backlog/issues/1798)). Loading the classifier lib from the base ref did not close that hole, because the workflow file itself came from the head.

`pull_request_target` would run master's copy, but the repo cannot use it. The ADR-0223 addendum of 2026-11-09 records that GitHub blocks that trigger by default in public repos, and `bin/check-workflow-run-interpolation` denies it in every workflow.

The gate now has two files:

- `.github/workflows/human-signoff-trigger.yml` runs on the PR's `pull_request` events with `permissions: {}`. Its one job runs `true`, and it decides nothing. Its run title `hs:<action>:<label>` reaches the gate as `display_title`.
- `.github/workflows/human-signoff.yml` runs on `workflow_run` of that stub and on `workflow_dispatch`. GitHub always runs master's copy of a `workflow_run` workflow. It resolves the PR from the run's head SHA, posts `pending` first, computes the verdict from API data and a checkout of master's lib, and then posts the verdict.

The verdict is a commit status with context `human-signoff` on the PR head. A check run made by a `workflow_run` job lands on master's SHA, so the PR would never see it. Branch protection pins the `human-signoff` context to app 15368, and that pin already accepts the `All checks settled` commit status this way. `bin/lib/human-signoff-classifier.sh` `hs_status_state` maps the verdict to the state: `pass`, `keep`, and `record` give `success`, `drop` gives `success` only when the gate is not red, and every other verdict gives `failure`.

The gate trusts a run only when its path is `.github/workflows/human-signoff-trigger.yml` and the head's blob of that file equals master's (`hs_trigger_trusted`). A PR that edits the stub therefore holds. The owner merges it with `gh pr merge --admin <N>` after reading the stub diff. This PR is one of them, since its own head gets no verdict from the new gate.

A dispatch on a head with no stub holds until the PR is updated.

To re-run the gate by hand, run `gh workflow run human-signoff.yml -f pr_number=<N>` from master. A dispatch from any other ref computes a verdict but writes nothing: each write job and the pending step carry `(github.event_name != 'workflow_dispatch' || github.ref == 'refs/heads/master')`.

A Dependabot-triggered `workflow_run` gets a read-only token, so its status POST fails with 403. The step warns with the dispatch command, and the owner runs it.

`bin/test-human-signoff-classifier` pins the trust boundary as text in `hs_trust_boundary_ok` (rules T1 to T10). Two items stay open:

- [backlog#1962](https://github.com/a-jay85/IBL5-backlog/issues/1962): nothing re-runs the gate when its verdict goes stale, as after a late VR gallery or a Dependabot run.
- [backlog#1958](https://github.com/a-jay85/IBL5-backlog/issues/1958): any PR-triggered workflow job can still post its own `human-signoff` status, because the protection pin names the shared Actions app and not one workflow.

## Update 2026-11-27: Dependabot dev-dependency minor bumps

The Dependabot dev-dependency exemption from the 2026-11-13 Update now covers minor bumps as well as patch bumps. `UI_DEVPATCH_JQ` in `bin/lib/ui-change-classifier.sh` accepts a changed devDependencies version when the `^` or `~` prefix and the major number stay the same and the minor number goes up. It still accepts a version whose minor stays the same and whose patch goes up. When the major number is 0, the minor must stay the same, because a caret range on 0.x treats a minor bump as breaking. The composer carve-out uses the same 0.x rule.

Every other condition stays. The author must be `dependabot[bot]`. The diff may touch only `ibl5/package.json` and `ibl5/bun.lock`. Nothing outside devDependencies may change, and no package may be added or removed. The packages that run inside the VR measurement (`pixelmatch`, `pngjs`, and any name containing `playwright`) still hold. The PR still waits on a clean VR gallery.

The owner chose this on 2026-11-27 after [PR #4261](https://github.com/a-jay85/IBL5/pull/4261) (typescript-eslint 8.73.0 to 8.74.0) waited for a manual label. The owner rejected an exemption for every UI PR with a clean gallery, because the gallery does not screenshot every page. `bin/test-human-signoff-classifier` pins the minor, major, downgrade, prefix, 0.x and toolchain cases in its `dp_` rows.

## Update 2026-11-27: post-plan carry

An owner approval now survives post-plan's own fix commits. Each fix commit made through `_commit_with_gate_fix(..., ledger=True)` records a fingerprint link in a ledger under the git common dir. After the harness posts its verdict comment, it runs `bin/owner-approve N --carry` when a dropped approval holds the PR. The script re-applies `human-approved` only under three rules: an unbroken ledger chain, a READY verdict for the head, and no gate file in the chain. The CI job still decides, since it keeps the label only on a bot record equal to the current fingerprint. A carry comment never counts as an approval. A fix-first `--finish` also records the fix's files, so a kept-unplanned note citing only those non-gate files does not ask the owner again.

## Update 2026-11-28: the gate reads the trigger event from the stub run (backlog#2028)

**Cause.** At `workflow_run: requested` time the payload's `display_title` is the PR title, because the stub's `run-name` has not rendered yet. Gate run 46084810698 logged the PR title for stub run 46084803620, whose API `display_title` is `hs:labeled:human-approved`. The gate runs sampled on 2026-11-27 all saw a PR title. No run classified itself as approving, its group never split, and the newest approval record found was dated 2026-11-25. The 2026-11-21 Update says the title reaches the gate as `display_title`. That claim holds only for the API.

**Trigger source.** The `mark-pending` job reads the stub run by `github.event.workflow_run.id` through the API and polls (60 tries, 3 s apart) until the run is `completed`. It reads the title only when the conclusion is `success`. The run must come from the stub path and a `pull_request` event, and its `head_sha` must equal the head the gate judges. Any failure gives `unknown`, which is not approving. The job limit is 10 minutes. `hs_fetch_trigger_event` in `bin/lib/human-signoff-classifier.sh` holds this logic.

**Concurrency.** A workflow-level group cannot read API data, so the group moved to the evaluate job and reads the outputs of `mark-pending`. The approving run gets an `-approve-<run id>` group. A run whose head is no longer the one open PR head gets a `-stale-<run id>` group, so a late older event cannot cancel the current head's run. Only that job has a group. The `post-status` and `needs-a-human-label` jobs skip a cancelled evaluate. If the head moves between the stale check and the group join, the PR can be left `pending`. A `workflow_dispatch` run on master clears it. The job-level group cancels an older run later than the workflow-level group did, so an older run can finish after the owner removed `human-approved`. The `post-status` job therefore reads the labels on the PR before it posts `success` for a `keep` or `record` verdict. It posts nothing when the label is gone or the read fails, and a later run or a `workflow_dispatch` run on master posts the verdict. A short gap remains between that read and the post. Requiring the newest `pending` to belong to the posting run was rejected. The surviving evaluate can come from the run that posted `pending` first, and that rule would leave the PR `pending`.

**Unchanged.** Master's copy of the workflow judges and the stub decides nothing. `hs_trigger_trusted` still rejects a stub edit before the action is used. The label-time and record-time wait still applies, and a moved head still supersedes. A re-run reads the same stub run. The head check and the live label read keep it from approving a later push.

**Rejected.** Switching to `types: [completed]` would leave the old `pass` live after `unlabeled` while the stub queues. Reading the newest label event from the PR timeline fails because a later label event can replace the one that started the run. Polling until the title differs from the PR title fails because a retitle during the poll defeats the comparison. Keying the group on the head SHA would let same-head events cancel the approving run.

## Update 2026-11-29: owner-approve re-runs post-plan on a stale READY (backlog#2077)

`bin/owner-approve` no longer refuses at once when a READY or READY WITH NOTES verdict covers an older tree than the PR head. On a plain approval that recorded a diff fingerprint, with no live post-plan run, it re-runs `bin/post-plan-now --state-changed` once, waits for that run, and arms only when the new verdict covers the head tree. A second stale verdict refuses. An approval with an unread fingerprint refuses as before, and a fix-first approval keeps its old handling.

The plain-approval head carry now also applies the rules of the 2026-11-27 Update. The head may move only through post-plan's recorded ledger fix commits, the chain must start at the approved fingerprint and touch no gate file, and the PR may have no UI path. `_oa_chain_carry` holds these checks for both `--carry` and the head carry. A re-fired run that pushes another Phase 7 fix therefore keeps the approval.

The wait after a re-fire allows 6000 seconds whatever `--timeout` says, because one post-plan pass may run 5400 seconds. When post-plan's own `--carry` has already re-added `human-approved` and auto-merge is on for the head, the call exits 0 with `RESULT: already-armed` and posts nothing.

Incident: on 2026-11-29 post-plan Phase 7 pushed ci-fix commits to [PR #4320](https://github.com/a-jay85/IBL5/pull/4320) and [PR #4321](https://github.com/a-jay85/IBL5/pull/4321) after a READY WITH NOTES verdict. The owner approved both, and each detached waiter refused within 8 seconds. Arming on the stale verdict was rejected, because it would merge CI-fix code that no reviewer saw.

## Update 2026-12-03: post-plan re-reviews its own Phase 7 ci-fix commits (backlog#2090)

Post-plan now re-reviews plan fidelity after its Phase 7 ci-fix loop moves the head tree. `_rearm_after_ci_fix` still refuses to arm with `refused-tree-moved`. After that refusal, `_rereview_fidelity_after_ci_fix` in `tools/postplan-harness/runner.py` calls `fidelity.re_review` on the head when the passing verdict covered the Phase 6.5 tree. That check shows the head moved only through the fix loop's ledger commits. A returned verdict replaces verdict 2 and its tree, and the harness re-posts the sticky with a **Re-reviewed tree:** line for the head. `bin/owner-approve` then reads a verdict that covers the head and arms on the owner's approval with no second post-plan run.

An indeterminate re-review writes nothing. The sticky keeps the old tree, and owner-approve re-fires post-plan once as the 2026-11-29 Update describes. A re-review that returns NOT READY is posted as NOT READY, so owner-approve refuses. The refused re-arm keeps the PR held; only the plan-fidelity verdict moves to the head.

Rejected. Letting `_rearm_after_ci_fix` arm on a re-reviewed head was rejected, because the review and conformance evidence still belongs to the Phase 6.5 tree.

## Update 2026-12-06: the gallery toolchain no longer holds a Dependabot bump

The owner chose on 2026-12-06 to let Dependabot patch and minor bumps of `@playwright/test`, `playwright-core`, `pixelmatch` and `pngjs` clear the hold like any other dev dependency. [PR #4572](https://github.com/a-jay85/IBL5/pull/4572) prompted it: the bump held on the `playwright` name match with a clean gallery.

This update revises two earlier claims. The 2026-11-13 condition that no bumped package belongs to the gallery toolchain no longer applies. The 2026-11-27 sentence that the packages inside the VR measurement still hold is retired with it. The 2026-11-13 install-script sentence "A toolchain bump holds because that code measures the gallery" is replaced by the self-test below.

The hold existed because a broken comparer could report zero changed pixels on every later PR. `bin/vr-build-gallery` now runs a comparer self-test before it writes anything. The test builds two 16x16 images in code and checks four things at the gate and strict thresholds. Identical images count 0 changed pixels. A planted 4x4 block counts exactly 16. A pngjs encode and decode returns the same pixel bytes. The decoded pair still counts 16. A failure exits 3, so the `Build VR gallery` step fails, the gallery artifact never uploads, and the gate holds as `vr-missing`.

A passing run writes `"comparerSelfTest": "pass"` into the gallery JSON. `ui_gallery_count` and `_ui_view_hits_rendered` in `bin/lib/ui-change-classifier.sh` hold any gallery without that marker. A memo-hit gallery from a run that never ran the self-test therefore holds too.

Every pixelmatch call in the VR stack goes through `ibl5/tests/e2e/vr-pixel-compare.ts`, so the self-test measures the same function the gallery uses. A Playwright capture bug still shows up as diffs against the committed PNG baselines. A new Chromium from an image-tag bump (ADR-0070) shows up the same way.

Only patch and minor bumps clear. A major bump, a 0.x minor bump, an added or removed package, a prefix change and a downgrade still hold. `bin/test-human-signoff-classifier` pins these cases in its `dp_` rows.

Open PRs whose head predates this change build a gallery without the marker. They hold until they rebase onto master and E2E runs again.

The owner accepted one residual risk. A hostile Playwright release could forge a clean gallery, and no check here defends against it.

## Update 2026-12-06: `@axe-core/playwright` leaves the gallery toolchain

The 2026-11-13 and 2026-11-27 Updates hold any bumped package whose name contains `playwright`. `_ui_toolchain` in `bin/lib/ui-change-classifier.sh` now treats `@axe-core/playwright` as outside that toolchain. A Dependabot patch or minor bump of it clears on a clean gallery like any other dev dependency.

The owner asked for this on 2026-12-06 after [PR #4572](https://github.com/a-jay85/IBL5/pull/4572) held. That PR bumped `@axe-core/playwright` 4.14.0 to 4.14.1 with eslint and vitest, and its gallery was clean. The VR run never loads the package. `ibl5/playwright.visual.config.ts` matches only the VR spec and the auth setup files, and only `ibl5/tests/e2e/helpers/accessibility.ts` imports the package, for the a11y smoke specs.

The carve-out names one exact package. Any other name containing `playwright` still holds, and so does a `playwright-core` entry nested under `@axe-core/playwright` in `bun.lock`. Case `dp_vr_graph_has_no_axe` in `bin/test-human-signoff-classifier` walks the relative imports from the VR config, the VR spec and the auth setup files. It fails when any file it reaches imports `@axe-core/playwright` or `axe-core`, so a later import into the VR path breaks CI before the exemption can go wrong.

The first 2026-12-06 Update removed `_ui_toolchain` and the `playwright` name match. So the carve-out above no longer has a function to live in. Every package it named now clears a patch or minor bump, a nested `playwright-core` entry and a lookalike name included. A major bump still holds. Case `dp_vr_graph_has_no_axe` stays as the check that the VR run never loads the package.

## Update 2026-12-11: the approving run records its diff when the head moves first

Before this change, the approving run for the `human-approved` label wrote no record once the PR head had moved. The eval step found its PR with `hs_resolve_pr`, which matches only an open PR whose current head is the run's SHA. On a moved head that lookup came back empty, and the run exited `hold` with `No open PR into master` before the fingerprint step. A head that moved later, during the gallery wait, posted `superseded` and also wrote no record.

That dropped real approvals. An update-branch merge moved the head before the approving run read the PR, as on [PR #4689](https://github.com/a-jay85/IBL5/pull/4689) and [PR #4590](https://github.com/a-jay85/IBL5/pull/4590). On PR #4689 the label landed at 19:57:58Z and the merge commit at 20:01:25Z, about 3.5 minutes later. All three approving runs behind these PRs (48863771289, 47692984329, 47696261204) exited `hold` at the PR lookup. The new head's run waited five minutes for a record that never came, then removed the label.

Now the approving run finds its PR through the old head when `hs_resolve_pr` comes back empty. `hs_resolve_moved_pr` reads `commits/<sha>/pulls`, which still lists an open PR whose branch holds the commit, and returns the one open master PR whose head is now another SHA. Only a run whose trigger is a `labeled` event for `human-approved` uses it. Every other run on a moved head still holds. The approving run then records the fingerprint of the three-dot diff at its label-time head. It posts no status for the old head and never drops. The new head keeps the label only when its own fingerprint equals that record. `hs_stale_head_verdict` in `bin/lib/human-signoff-classifier.sh` makes the call: it returns `record` only for the approving run with a valid fingerprint, and `superseded` for every other verdict on a moved head. The eval step keeps `verdict=superseded` and sets a separate `stale_record` output, which opens the write job.

The record only says what the owner approved. Any other diff still drops, as the 2026-10-19 Update requires. `hs_record_write_ok` still refuses the record after a newer label, a revoke, or a removed label. `bin/test-human-signoff-classifier` replays the PR #4689 sequence in a real git repo, runs the eval step's PR lookup from the workflow text against a canned PR #4689 body, and pins the workflow wiring with mutants.

## Update 2026-12-15: a composer bump may also edit PHP tests and add a required dev library

Dependabot PR [#4689](https://github.com/a-jay85/IBL5/pull/4689) bumped PHPUnit and eight other packages, and it held for the owner for two reasons. Its diff also edited four PHP test files. Its lock also added `sebastian/version-requirement`, a library that the new PHPUnit requires. `ui_composer_exempt` now accepts both shapes.

- A changed path may be a PHP file under `ibl5/tests/`. The classifier still holds a path with a `.` or `..` segment, any path under `ibl5/tests/e2e/`, and any path that `UI_PATH_RE` matches. No web entry loads `TestAliasesBootstrap` or `TestApplicationFactory`, the two app classes that reference the test tree.
- The head lock may add a package to `packages-dev`. The added package must be a library with a stable version. Its source must come from `github.com` and its dist from `api.github.com`. A package that the same PR bumps must name it in `require`.
- A removed package, a package added to `packages`, a package moved between sections, and an added `composer-*` package all still hold. A lock that only adds a package also holds, because at least one existing package must pass the bump check.

The workflow still runs the base-ref classifier and reads the PR head as data. `bin/test-human-signoff-classifier` has a case for each hold above, and it replays PR #4689 from trimmed lock fixtures.

## Update 2026-12-20: a head whose PR already merged posts no status

A `human-signoff` run queued before its PR merged can start after the merge. It found no open PR and marked the merged head failed. Seven PRs hit this on 2026-12-20.

The evaluate step now calls `hs_head_pr_merged` in `bin/lib/human-signoff-classifier.sh` when no open PR resolved, the trigger stub is trusted (rc 0) and the run came from the trigger. The helper asks `commits/<sha>/pulls` for a PR with this head that merged into master. On a match the step writes `verdict=skip-merged`, logs a notice and leaves `pr` empty. The `human-signoff status` job skips that verdict, so the head keeps its newest status. That may be the `pending` that `mark-pending` posted at queue time. The label and fingerprint jobs already skip it.

A lookup failure, a closed unmerged PR, a PR merged into another base, a changed trigger stub and a manual dispatch still hold. The `gh pr merge --admin` text stays on that hold only.

## Update 2026-12-22: the approving run records the time of its own label event

The evaluate job set `approved_at` from the newest `human-approved` labeled event on the PR. A run from an earlier add that finished after the re-add's run (its head already stale) then carried the re-add's time, passed the write-time `newer-label` check, and overwrote the re-add run's record.

The evaluate step now passes the stub run's `created_at` (`github.event.workflow_run.created_at`) to `hs_newest_label_at`, which returns the newest labeled event at or before it. The late run gets its own label time, the existing `newer-label` check sees the re-add, and the late write is skipped. An empty or bad bound fails closed with an empty `approved_at`. `hs_drop_hold` still calls the helper with one argument. Backlog#2353.

## Update 2026-12-22: the parity loop's day PR needs no sign-off

The owner asked in [PR #4947](https://github.com/a-jay85/IBL5/pull/4947): "there should be no human-signoff check for parity loop PRs". That PR changed the loop's watcher and left the gate alone, so a day PR with a UI file, an unreadable path list or a missing gallery would still have waited for the owner. [backlog#2579](https://github.com/a-jay85/IBL5-backlog/issues/2579) tracked the gap. None of the 14 day PRs from #4679 to #4943 waited on it.

`hs_parity_loop_pr` in `bin/lib/human-signoff-classifier.sh` now recognizes the day PR, and the evaluate step gives it the `not-ui` verdict without waiting for the gallery. Two facts from the pulls API must both match:

- The head branch is exactly `jsb-parity-integration`. Since [ADR-0300](0300-jsb-parity-local-mode.md) the loop opens no other branch. The older `jsb-port-*` and `jsb-capture-*` lanes, and hand-written branches about the loop, are judged as usual.
- The head repository is this repository. A fork can use any branch name, so a fork PR never gets the exemption.

An empty value in either fact means no exemption. The holds for a missing open PR, a changed trigger stub and a missing classifier lib run earlier and still apply to the day PR. Master's copy of the lib decides, so a PR cannot widen the exemption for itself.

This accepts one risk. A day PR that changes the site's look can merge without the owner seeing it. Anyone with push access can also use the branch name to skip sign-off. The other required checks still run on the day PR.

## Update 2026-12-22: label events the gate ignores

The verdict reads one label, `human-approved`. Every other label event still ran the whole gate. In the window measured on 2026-12-22, 276 of 567 trigger runs came from a label the gate ignores. Each one posted `pending`, ran the evaluation and wrote the same verdict again.

- The stub `.github/workflows/human-signoff-trigger.yml` now skips its job when the event names a label other than `human-approved`. The run still completes, with conclusion `skipped`, and the title still names the action and the label.
- The `ignored` step in `.github/workflows/human-signoff.yml` runs before the `pending` post. It reads the stub run by id through the API, because the `requested` payload carries the PR title and that title is untrusted. A skipped run that names an ignored label sets `ignored`. The gate then skips the evaluation and every status write, so the verdict on the head stands.
- A failed read, an unfinished run, an empty label or a missing master library leaves the full gate running.
- An ignored run gets its own `-ignored-<run id>` concurrency group, so it cannot cancel a live evaluation of the same PR.
- A PR that holds `human-approved` with a pending or missing status still gets the full gate. `hs_drop_hold` defers a revoke while another gate run is unfinished (backlog#2157), and that revoke may be waiting on this run.

The build rejected a switch to `types: [completed]`. The drop-hold check needs the approving gate run to exist while its stub is still queued.

The trust check compares the stub's blob on the PR head with master's. A branch that predates this change therefore holds for a human until it picks up master.

## Update 2026-12-28: the job that decides the verdict posts it

Run 52317420543 decided its verdict and then waited 39 minutes for a runner before `post-status` put the status on the PR head. The evaluate job had checked out the PR head, so it could not hold a write token, and a second job had to post every verdict (backlog#2990).

The evaluate job now posts each verdict that needs no other write. Its `poster` output names who posts, and `hs_status_poster` in `bin/lib/human-signoff-classifier.sh` decides it.

| Verdict | Who posts the status |
|---------|----------------------|
| `pass`, `hold`, `keep` | evaluate |
| none, because the evaluate step crashed | evaluate, as `failure` |
| `record`, `drop` | `post-status`, after the write job |
| none, because evaluate's runner died | `post-status`, as `error`, unless this run's own verdict is already on the head |
| `superseded`, `skip-merged` | nobody |

**Token and checkout.** Evaluate holds `statuses: write` and four read scopes. It has no PR-head working tree. `.hs-base`, the checkout of master, is the only tree in its workspace. Three reads replace the old checkout:

- `hs_fetch_head` fetches the head commit into the object store of `.hs-base`. The token travels in the environment, so git never writes it to `.git/config`.
- `hs_trigger_trusted` reads the stub's blob from that commit with `git ls-tree`.
- `hs_head_data` writes the four dependency manifests under `ibl5/` to a new temp directory for the Dependabot exemptions. It copies regular files only, so a symlink never reaches a reader.

**Unreadable head.** A head commit that the job cannot fetch now holds the PR. Before this change, a failed head checkout ended the job with no verdict.

**Patch-id.** `git diff` now runs in the checkout of master, so it reads master's `.gitattributes`. An approved PR that edits `.gitattributes` can get a new patch-id. That PR drops its label once and needs a fresh approval.

**Jobs that stay separate.** `mark-pending` keeps its own job because evaluate's concurrency group reads its outputs. The settle and merge-line steps stay in `post-status`, so evaluate gets no `actions: write`.

## Update 2027-01-01: one write job, and a late run re-reads the head

On 2027-01-01 the gate removed `human-approved` from four PRs that the owner had approved (backlog#3039). Runner queues were hours long that night. The job logs and the Actions API show two causes. All times are UTC.

**First wave, 07:46 to 10:40.** No approving gate run existed. The owner applied the labels at 05:16. GitHub created no stub run for the label event on PRs 5034, 5149 and 5151. For PR 5080 the stub run 53093370685 succeeded, and no gate run followed it. So nothing wrote a fingerprint record, and a later run of each PR revoked the label.

| PR | Run that revoked | What it read |
|----|------------------|--------------|
| 5034 | 53093372150 | no record, no run in flight |
| 5080 | 53093364321 | no record, no run in flight |
| 5149 | 53107249123 | no record, after one `deferred` hold |
| 5151 | the revoke at 10:40 | no record, after one `deferred` hold |

**A stale read and a false message, 11:21.** Run 53110057842 judged PR 5034 and stopped reading comments at 10:30:43 with no record found. Run 53109227528 wrote record `7dd6a654` at 10:33:03. The write job of the first run then waited for a runner until 11:21:30. It found that the record differed from its own fingerprint `68bbfe8b` and removed the label. Its comment said that no record exists. The live head was `5a3b601f` by then, also with fingerprint `68bbfe8b`. One blank added line had moved in a merge of master, and the fingerprint counts whitespace, so the diff had changed under the gate's rule.

**Live-head read.** A late run of an older head no longer revokes. The write step re-reads the live PR head before a revoke. When the head has moved, the run sets `held=moved`, removes nothing and posts nothing. The newer head's own run judges the label. A failed or malformed read goes on to `hs_drop_hold`, which revokes as before.

**The comment names the true cause.** `hs_drop_hold` sets `HS_DROP_NOW`. A run that started with no record and finds a differing one at write time now says that the diff changed. The comment for a missing record says that GitHub may never have started the run that records it.

**One write job.** The steps of `human-approved fingerprint` and `needs-a-human label` moved into `human-signoff status`. Each step keeps the condition of its old job. The job holds the union of the three old grants: `contents: read`, `checks: read`, and write on `statuses`, `actions`, `issues` and `pull-requests`. It checks out master only and fetches no PR object. Evaluate handles PR head objects, so it stays a separate job and its grants did not change.

| Measure | Before | After |
|---------|--------|-------|
| Queue waits in a row for an approval or a revoke (the stub and `mark-pending` wait side by side) | 4 | 3 |
| Queue waits by `needs` edges, with the stub counted | 5 | 4 |
| Runner jobs per approval | 6 | 4 |
| Runner jobs per `pass`, `hold` or `keep` | 5 | 4 |
| Runner jobs per ignored label event | 1 | 1 |

**The trigger stays `requested`.** Two options were open:

- Keep `requested`. An ignored label event takes one short `mark-pending` job, and `mark-pending` still polls the stub run.
- Switch to `completed`. An ignored label event would take no runner, and the poll would go away. After the owner removes the label, the old success would stay live for a stub wait plus a gate wait.

The rejections of `completed` on 2026-11-28 and 2026-12-22 stand. An approval waits in 3 queues in a row under both options.

**A head can stay pending.** Suppose GitHub drops the approving run. The newer head's run finds no record and defers, because an older head's run is still unfinished. That late run then holds as `moved`. The newer head stays `pending`, which blocks the merge. The same head stayed `pending` before this change too, because the late run posted only on its own head. The sweep in `bin/settle-pr-status` dispatches the gate for a head that has been `pending` for more than 7200 seconds. It skips the dispatch while any of the newest 100 gate runs is unfinished, or when those 100 runs reach back 90 minutes or less, so a busy night can take much longer. The dispatched run revokes the label and posts a failure. The owner then applies the label again.

**Left alone.** Both of these would loosen the gate:

- A fingerprint that ignores whitespace. A moved blank line still drops the label.
- A record written from an approving stub run that got no gate run. With no record, the gate still revokes.

Two follow-ups are filed. [backlog#3046](https://github.com/a-jay85/IBL5-backlog/issues/3046) covers the stub poll, which gives up after 60 reads at 3 seconds apart. [backlog#3047](https://github.com/a-jay85/IBL5-backlog/issues/3047) covers a `mismatch` revoke that does not wait for a re-approval in the queue.
