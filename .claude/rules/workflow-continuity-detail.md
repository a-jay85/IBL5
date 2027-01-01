---
description: Post-plan engine internals — compiled harness only (a crash posts the failure comment and DM, then stops), what `--auto`'s skip gate does, and how a PR merges (armed only when the slim review seat is clean, then CI and human-signoff decide).
last_verified: 2027-01-01
paths:
  - ".claude/skills/post-plan/SKILL.md"
  - ".claude/skills/ship/SKILL.md"
  - "tools/postplan-harness/**"
  - "bin/automouse/run"
  - "bin/automouse/self-heal"
  - "bin/lib/wt-guards.sh"
no-adr: lazy companion relocating existing workflow-continuity.md guidance behind a glob; no new decision surface
---

# Workflow Continuity: Post-Plan Detail

Internals behind `.claude/rules/workflow-continuity.md` § Post-Plan. Read before debugging or changing a post-plan run.

## Worktree setup and stacks

Background for `.claude/rules/workflow-continuity.md` § Worktree Setup.

Skip creation only when this task's worktree already exists (or the plan names one).

`bin/wt-stack stop` acts only on a stack that `start` brought up, so a stack the user started with `bin/wt-up` keeps running.

## Engine

`bin/post-plan-now --auto` spawns a detached, launchd-supervised post-plan run on the current
branch; it survives you closing Claude Code. Engine selection:

- **Compiled post-plan harness** (`tools/postplan-harness`). It is a
  deterministic sequencer with bounded LLM calls. `bin/post-plan-now` pins the MAIN-CHECKOUT
  copy and ignores the worktree's (ADR-0092).
- **No fallback session** (ADR-0284). A harness exit outside 0, 3, 7 and 76 posts the failure
  PR comment, sends the crash DM and exits with the harness rc. No `claude -p` session starts.
  A missing `$HARNESS/run` refuses with exit **1** before any lock or launchd job.
- **No partial resume.** The harness runs one read-only review seat itself
  (`harness/slim_review.py`, ADR-0328) and posts its findings in the sticky
  `<!-- pr-ready-verdict -->` comment. An important finding or a degraded seat leaves the PR
  unarmed with one DM. It exits **0**, **1**, **3**, **75** (usage pause) or **76** (GitHub unreachable).
  There is no plan-fidelity review or verdict.
  Exit **3** is the fail-closed sentinel.
  These reach it: a rebase conflict, a **diverged remote head** (the PR branch was rewritten
  on GitHub), a **folder that could not follow the remote head** (`uncommitted-edits` or
  `sync-failed`), a push that landed during that sync (`unchecked-remote-head`), a **local gate denial** (a `bin/pre-commit-hook` or `bin/pre-push-adr-hook`
  refusal), a **usage limit** (`llm-usage-limit`),
  an **expired login** (`llm-auth-expired`), and a **hung step**: `subprocess-timeout` (a
  bounded step past its timeout, git calls included) or `precommit-hang`
  (`bin/pre-commit-hook` past 300 s). The `RESULT:` line names the step. When
  `bin/post-plan-fleet`'s 90-minute timeout fires, its DM names the last step started.
  The run stops for a human. After a usage limit,
  re-run `bin/post-plan-now` once it resets. After an expired login, run `claude`, `/login`, then re-run.
  A remote head that only adds merged stacked child PRs is adopted after the phase 6 review. The harness disarms, then reviews, runs CI and arms once more. A second move is `remote-head-diverged`.
  A conflict on a generated file flagged `regen_on_conflict` in the ladder's `GENERATED_FILES`
  registry skips the LLM resolver. Two entries carry the flag: `ibl5/phpstan-baseline.neon` and
  the glob `ibl5/tests/e2e/smoke/visual-regression.spec.ts-snapshots/*.png` (that one directory
  only). For a VR PNG both sides modified, the harness takes master's copy with no generator run;
  a modify/delete conflict still goes to the resolver. The branch's screenshot is dropped on
  purpose. Visual Regression stays red until a human applies the `update-baselines` label, which
  regenerates it in CI. The harness never adds that label. For the baseline, once every other
  conflicted file resolves, the harness takes master's copy, runs
  `bin/regen-baselines` on the merged tree and commits the output in the replay. It then
  rewrites that file's section of the lost-work pre-patch to the master-to-merged diff, so the
  proof checks every other file unchanged. A generator that fails, times out or writes a file
  outside its registry outputs declines with `resolver declined: <path>` (exit 3).
  `conflict_rung` reads `regen` when no file needed the resolver.
  `ibl5/bun.lock` and `ibl5/composer.lock` are rebuilt when both sides changed them
  (`tools/postplan-harness/harness/lockfile_regen.py`). The manifest resolves first.
  The harness then checks out master's lockfile, runs the registered bun or composer command
  with scripts off (600 s bound), stages the result, and logs
  `phase2: lockfile regenerated: <path> via <cmd>`. The proof treats the lockfile like the
  baseline. A failed regen exits 3 with `lockfile: <path> (regen failed: <cmd> ...)`. Other
  lockfiles and the stacked `--onto` path exit 3 with `lockfile: <path>`.
  A first resolution that fails the lost-work proof goes through the four-rung conflict ladder
  before exit 3 (rung 1 also rebuilds conflicted golden snapshots):
  `tools/postplan-harness/README.md` § Conflict ladder.
  The arming hold for an auto-resolved conflict, condition (14), reads a marker file the
  harness binds to the resolving commit. At each rebase start the harness drops the marker
  when that commit has left the branch history (a squash or rebase) and logs
  `postplan: conflict flag dropped as stale`. A marker whose commit is still in history
  keeps the hold until a `CONFLICT-REVIEW=CLEAN` verdict covers the current head.
  Detail and the empty-marker rule: `tools/postplan-harness/README.md` § Safety model.
  On exit 3 the harness writes `blocked-ship.txt` in its run dir. What it holds, the `bin/postplan-fix` paste line and the `bin/post-plan-fail-dm` hold: `.claude/rules/workflow-continuity-blocked-ship.md`.

On the commit path that detection is structural: any non-zero `git commit` is treated as a
gate denial, so a hook message nobody enumerated in `_LOCAL_GATE_MARKERS` is still caught.
`bin/post-plan-now` also exits **6** from its in-flight duplicate-run guard.
It refuses a second supervised run while the slug's launchd job is loaded. `--force` bypasses it.
It also exits **7** when run from the main checkout (ADR-0062). Nothing was fired.
`cd` into the target worktree and re-run.
Post-plan arms auto-merge only when the slim review seat passes (ADR-0328) and the /pr-review done marker exists or the PR is exempt (ADR-0332). An important finding or a degraded seat leaves the PR unarmed for the owner. A hold also disarms an armed PR. Once armed, the required CI checks, plus the `human-approved` label on a UI diff, decide the merge.

The `pr-review-done` marker must match the PR's current tree or the same PR diff. A patch-level bump of ibl5/package.json and ibl5/bun.lock, proven by harness/boring_bump.py, needs none (ADR-0332 addendum 2026-12-31). `bin/review-late-push-starter` starts the review once CI is green and the run has ended (addendum 2026-12-16). The tail of the `bin/pr-review-now` runner then calls `runner.py --review-done-settle`, which arms the PR through the same gate. A marker with an important finding that no diff line carries, or a degraded review, holds the PR. A PR with no post-plan sticky is left alone, so Dependabot, hand and hotfix PRs merge as before.

**PR-cycle skips.** `bin/pr-cycle` skips human-only holds. A DIRTY one gets rebase-only,
a BLOCKED-CHECK one a red-CI rescue, and a stale one a full run:
`tools/postplan-harness/README.md` § Held-unchanged skip, § Rebase-only mode and
§ Red-CI rescue.

**Conflict autofix.** When a fleet run ends in a rebase conflict, `bin/post-plan-fleet` runs one `bin/postplan-fix --headless <PR>` per (PR, head SHA), recorded under `conflict-fix/<pr>` in the pr-cycle-watch state dir. On `result=committed` it re-fires post-plan once. That run replays it onto a newer `origin/master`, then proves, reviews and pushes. Any other fix result gives up, restores the worktree to the pre-fix head when the bot rebase is unpublished, and DMs the paste line. That includes `result=clean` (`gave-up-clean-unproven`, since a clean rebase writes no pre-merge manifest). A re-fire gives up the same way when it ends in a rebase conflict again (`gave-up-refire-conflict`), times out (`gave-up-refire-timeout`) or prints no `RESULT:` line on an exit other than 75 (`gave-up-refire-no-result`). A paused re-fire (exit 75, or `kind=usage-pause-dirty`) keeps the bot rebase in the worktree. Any other re-fire counts as fixed only on proof. Proof is an exit-0, non-DECLINED run whose terminal word is `shipped-armed`, `already-shipped`, `shipped-held` or `rebased-held`, or the fix commit being on `origin/<branch>`. Without proof, the runner restores the worktree when the bot rebase is unpublished and origin has not moved (`gave-up-refire-unshipped`). Otherwise it keeps the worktree and gives up (`gave-up-refire-unproven`). A re-fire that counts as fixed but did not ship, hold or rebase keeps its own outcome. Outcome words: `conflict-fixed` (reason = the re-fire's outcome) and `conflict-fix-gave-up` (reason = why). `bin/pr-cycle` passes `--conflict-fix-prs=` by default. `PR_CYCLE_CONFLICT_AUTOFIX=0` turns it off. The tick's DIRTY rescue goes through `bin/pr-cycle` and takes the same route. The re-fire passes `--conflict-head0=<sha>` with the pre-fix head, and `bin/post-plan-now` then skips its `bin/wt-sync-tick --only` merge, which would replay the fixed conflict. When a condition in `ppn_conflict_skip_check` fails, the sync runs and can refuse as before.

## What `--auto` adds

`--auto` adds exactly one safety gate; a bare `bin/post-plan-now` skips it, because running it by
hand IS the decision to ship. The gate: **skip** when already inside a headless/automouse
run. The automouse runner fires post-plan itself.

It does **not** hold post-plan for a "risky" plan. Post-plan **always** runs and opens
the PR. Phase 6.5 then arms it by the rule in the section above.
`bin/docfix-split` opens one PR per non-empty pile. The same arming rule covers each pile.

## Ad-hoc branches

An ad-hoc branch with no plan file makes post-plan run **plan-blind**. That is expected,
not an error. The same arming rule applies.

A plan-blind `bin/post-plan-now` fire runs `bin/capture-intent --auto` itself, before it
detaches. It refuses with exit 11 only from a shell that has a session id. In any other shell
a failed capture prints a warning and the fire goes on. The capture keeps an existing intent
file until the owner types a later message or the branch name is reused (ADR-0339).

The per-branch arming marker is `$(git rev-parse --absolute-git-dir)/postplan-ready`. Only
`~/.claude/hooks/auto-commit-reminder.sh` reads it, using it to decide which nudge to show
at turn-end: unarmed tells the model to commit and, if the work verified clean, end its reply with the `cd <worktree> && bin/post-plan-now` paste line; the model must not run `bin/post-plan-now` or /post-plan, as the branch is unarmed (unless the creator-session marker below matches); armed shows `bin/post-plan-now --auto`. Nothing else
watches the marker or fires post-plan when it appears.

The creator-session marker is `$(git rev-parse --absolute-git-dir)/wt-new-session`. `bin/wt-new`
writes `$CLAUDE_CODE_SESSION_ID` into it when it creates a new branch. It writes nothing for a
human run or for `--existing`, whose branch can carry earlier work. The same hook reads it: when
the marker matches the Stop payload's `session_id`, the nudge says ship with
`bin/post-plan-now --auto` once the whole task verified clean. Any other session gets the hold
text. The marker is session-scoped by content, so a later session in the same worktree never
inherits the ship default the way it would inherit `postplan-ready`.

## No deadlock

`/post-plan` resolves the **highest-numbered** plan variant for the branch slug (`<slug>-3.md`
beats `<slug>-2.md` beats `<slug>.md`; a non-numeric suffix like `-shared-context.md` is never a
variant), so no handoff file is needed, and the detached child reparents under launchd and clears
its own plan-gate independently. Override the selection with `bin/post-plan-now --plan <abs-path>`.

When no `<slug>.md` exists at all, resolution falls back once to a **slug-drift** match:
exactly one `<prefix>-<slug>.md` (the shape `/plan` produces when the plan filename and the
branch name disagree). An adopted drift match HOLDS auto-merge for that run via arming
condition (13), because adoption is a guess; two or more candidates is ambiguous and stays
plan-blind.

## jsb-native landing flow

A plan with work in the private jsb-native repo lands that half first (ADR-0357).

1. Branch in a nested jsb-native worktree off fresh `origin/main`. Run `bin/jsb-native-wt <IBL5 worktree> <slug>`. It fetches first and leaves out `parity/recordings` (about 2.7 GB), using the pattern file that jsb-native's `t3.json` names. The recordings stay in git, and a commit from such a worktree keeps them. When the work reads or adds recordings, pass `--with-recordings`, or run `git -C <IBL5 worktree>/jsb-native sparse-checkout disable` later. Tests that need recordings skip with that command in the reason.
2. Push the branch. The `parity-tests` job runs on the `jsb-native-docker` runner. It must be green, with every skip listed on `skip_allowlist.txt`.
3. Open a PR into jsb-native main. Wait for green, then squash-merge it.
4. Wait for `parity-tests` to go green on the main merge commit.
5. Write `**jsb-native commit:** <40-hex main sha>` under `## Outcome` in the IBL5 plan, below the `**Proof:**` line.
6. Fire the IBL5 post-plan. The harness holds the PR unless that commit is on main and its `parity-tests` run succeeded. The named proof test must exist there, be off the allowlist, and sit in a file that commit changed.
7. For a runner image change, run `tools/ci-runner/start.sh` in jsb-native. It checks that the runner is idle and tags the old image `:prev`. It keeps the registration in the `jsb-native-ci-runner-state` volume. `start.sh --rollback` brings `:prev` back.

If `parity-tests` was pending or red when post-plan ran, fire post-plan again once it is green.
A plan with jsb-native work carries the line from the start, as `**jsb-native commit:** pending`. That holds the PR as `malformed-marker` until step 5 fills in the commit.
Without the line, the check looks for jsb-native work in the Proof line and in the Critical Files entries, and holds with `no-marker` when it finds some. `bin/check-plan` gate `[JCL]` looks at the same two places when the plan is written. The post-plan check also holds when a jsb-native entry sits beside a Proof test that IBL5 does not define, which the gate cannot know yet. Mark a file the plan only reads as `(read-only reference)`, and leave out wording that says the file is edited, added, new, changed, created, modified, updated, committed, extended, written or landed in jsb-native, or that it is `outside the IBL5 diff` or `not this diff`, because that wording counts as work even beside the mark.
The harness copies the commit line, the Proof line and a `**jsb-native files:** changed|reference only` line into the PR body's outcome block. A run that cannot find the plan reads them there and gives the same answer.

**The runner checks the landing too.** `bin/automouse/run` and the merged sweep in `bin/automouse/self-heal` file a plan as done only when `plan_jsb_native_landed` (`bin/lib/wt-guards.sh`) passes. Unmerged or unverifiable commits hold the plan in `skipped/` with a report and a `<plan>.md.jsb-hold` record. The hold clears once the IBL5 PR and those commits are both merged. A commit that landed amended, or changed in review, still reads as unmerged, so close that plan by hand with the commands in the report. This check reads commits only. The merged sweep also keeps its older hold on uncommitted files in jsb-native.
