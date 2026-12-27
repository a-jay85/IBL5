---
description: Read-on-demand detail for _architect-contract.md — incident callbacks, counter-examples, procedure elaboration, and taxonomy rationale moved from the rules spine. The plan-architect reads only its § Outcome and Proof lines, when the contract sends it there; load the rest only when editing the contract.
last_verified: 2026-12-26
---

Read-on-demand companion to `_architect-contract.md` (the plan-architect's output contract). This file holds the incident callbacks, counter-examples, procedure elaboration, and extended rationale for each operative rule in the spine. The plan-architect never reads it — the spine's pointer lines name the specific section to open when editing the contract.

## What the plan MUST produce

### Why edit anchors are quoted, not summarized

The edit anchor rule is a **correctness / disambiguation** aid, not a token optimization. The impl agent already greps-then-slices and never reads a whole file to locate an edit, so anchors reduce ambiguity, not tokens. Do not present them as a token optimization: a framing that says "quote the anchor to save tokens" invites the impl agent to skip it when it believes the edit site is obvious — which is the exact moment a first-try Edit failure is most likely. The mandate is disambiguation, and it holds regardless of how obvious the site looks.

### Why negative-path rows name the mutation they catch

An assertion whose catching mutation you cannot state is vacuous: it survives a rewrite that guts the behavior it claims to pin. A later remediation pass can drop or hollow it without any check going red — the test stays green through the exact regression it was written to catch. Naming the mutation converts the row from a documentation claim into a mechanical predicate: a concrete statement that anyone can independently check remains true after the next refactor.

### Mutation-statement counter-examples

**Compliant:** "asserts the roster count is 25 — replacing `count($roster)` with `0` makes this assertion fail."

**Non-compliant:** "asserts roster totals are correct" — no mutation named, so nothing distinguishes a real behavioral assertion from a static source grep that is green from birth and stays green through the exact regression it was written to catch.

Write the mutation as a clause in the row's "What to verify" cell, ahead of any trailing tag, so an implementer cannot substitute a text grep without leaving the stated mutation unmet, and a later reviewer inherits a stated predicate instead of having to re-derive the row's intent. If you cannot state the catching mutation, the row is not yet an assertion. Rewrite it until you can.

**Tool-output tokens after the closer.** The consequence after the `⇒` is scanned like any other cell text. Name a PHPStan identifier or any other tool-output string in prose outside backticks, and cite the test or the file the diff carries. `bin/check-plan` gate `[MU]` rejects a backticked identifier that no tracked file holds. A tool-output string the gate does not recognise still leaves the row UNREALISED at Step 6.7, so keep every tool-output string out of backticks. The same gate rejects a backticked directory token with no tracked file beneath it; cite a file the diff creates beneath it instead.

**Non-compliant (bundled claims, one mutation).** Row 17 at `~/claude-plans/plan-review-dm-outcome-update.md` line 510 asserted three claims (the sweep fires on interval, `clearInterval` stops it, a re-entrant call is a no-op) and named one mutation, deleting the `sweeping` flag. The "fires on interval" claim had no catching mutation. The shipped test called `clearInterval` before advancing the fake timers, so it passed with the interval code deleted. It merged in PR #2294 and PR #2636 repaired it. The compliant form is three rows, or one row naming three mutations: delete the `setInterval` call, delete the `clearInterval` call, delete the `sweeping` flag.

**Non-compliant (restated logic, pre-plan era).** `testPostToChannelStripsHashFromChannelName` in `ibl5/tests/Discord/DiscordIntegrationTest.php` (line 175) asserts `ltrim('#transactions', '#') === 'transactions'` and never calls `Discord::postToChannel` in `ibl5/classes/Discord/Discord.php` (line 346). Deleting the strip from production leaves it green. `ibl5/tests/Discord/DiscordTest.php` (lines 77 and 99) copies the TradeProcessor branch into the test body under a `// Simulate the TradeProcessor logic` comment.

**Non-compliant (pre-seeded state, implementation deviation).** Row 23 of the same plan family said to burn to FORCED via `set_ack '' 400`. The implementer wrote `printf 'ao6\tFORCED\n' > "$STATE"` in that plan family's bash test harness, so the retry ladder never ran. PR #2641 repaired it. The plan text was correct, so plan wording could not have caught this case. The **Negative check** step (apply the named mutation, see the row go red, restore it) is the defense. <!-- slop-ok -->

**Non-compliant (guarded assertion).** PR #2663 (`if packet_dir in prompt:`) and PR #2574 (`if body_edits:`) put the assertion behind a guard. When the guard is false the assertion never runs and the test passes.

**Compliant exemplar (extract and run).** `bin/test-automouse-postplan-engine` (lines 71 to 74) awk-extracts the real runner span and `eval`s it, so the test executes production text. Its row 12-neg is the mutation control.

**Example mutation clause.** "delete the `--model` arm ⇒ this assertion fails" is the shape a mutation clause in the "What to verify" cell carries. <!-- slop-ok -->

**Restating shapes that satisfy nothing.** A test seeds a state file instead of driving the loop N times, cancels before time advances, or asserts behind an `if` that can be false. Each passes with production reverted.

**Rejected executable gates (measured 2026-10-02 for backlog#922).** A comment regex over test code (`to simulate`, `simulate the X logic`) hit 13 of 1603 test files, with 2 real instances. A PHP heuristic that flags test methods whose body references no production class flagged 238 of 9031 methods. Sampled hits such as `ibl5/tests/Bootstrap/FilterFunctionTest.php` and `ibl5/tests/YourAccount/BuildRedirectUrlTest.php` call production global functions and are false positives, and the heuristic sees only PHP while the plan-originated cases are TypeScript and bash. The fix therefore lives in plan guidance. A plan-time mutation-presence check would need `bin/check-plan`, which backlog#947 owns. Superseded 2026-10: the keyed-section form made the plan-time gate buildable; see § Executable mutations. <!-- slop-ok -->

### Executable mutations

A plan states each catching mutation as data in a `## Executable Mutations` section. One entry per post-impl CLI-executable row:

````text
```mutation
row: 20
file: .github/workflows/merge-digest-notify.yml
match: <one line copied verbatim from the file>
replace: <the same line with the mutation applied>
```
````

- **Keys.** `row:` names a post-impl CLI-executable matrix row. `file:` is a repo-relative path. `match:` is a single-line literal that must occur exactly once in the file. `replace:` is a literal; an empty value deletes the match. `check:` is optional and defaults to the row's location cell after gate `[V]` strips its backticks. An override must itself pass gate `[V]`'s runnable test.
- **Literals.** Both values are single lines, compared byte for byte. No regex and no escapes.
- **Paths.** A leading `/`, a `..` segment, a `.git/` prefix, or a symlink is rejected. The file must exist in the tree or be named in `## Critical Files`.
- **When prose stays.** A row whose mutation needs a DB, a browser, GitHub Actions, or a multi-line edit ends its "What to verify" cell with `(mutation-prose: <reason>)`. The reason is 15 or more characters. A `(one-time-check:)` row needs neither.
- **Who runs it.** `bin/check-plan` gate `[XM]` checks the grammar and coverage at plan time. `/post-plan` Phase 5.0 runs `bin/lib/plan-exec-mutations`, which applies each entry, requires the check to exit non-zero, reverts, and verifies the tree byte-identical. Arming condition (19) holds on any result other than `TRIPPED`.
- **Slow checks.** Each row's check runs at least twice, once as the baseline and once under mutation. `bin/lib/plan-exec-mutations` bounds each run with a 30 s floor and a 300 s ceiling, sets the mutated bound to twice the measured baseline, and stops starting rows once an 1800 s budget is spent. Whole suites measured on 2026-11-02 took 47 s (`bin/test-check-composite-contracts`), 142 s (`bash bin/test-wt-gc-tick`) and 191 s or more (`python3 -m pytest tools/postplan-harness/tests/ -q`). Rows that ran them held PRs [#3667](https://github.com/a-jay85/IBL5/pull/3667), [#3633](https://github.com/a-jay85/IBL5/pull/3633) and [#3673](https://github.com/a-jay85/IBL5/pull/3673) on exit 124. Point `check:` at the one test file the mutation touches, or add a `-k` or `--filter` expression.

### Critical Files parsing — counter-examples

Canonical markers: `(reference)`, `(read-only)`, `(read-only reference)`, `(verify)`, `(verification)`, `(template)`, `(no-edit)`, `(no-change)`, `(unchanged)`, `(context)`, `(conditional)`. All tokens match as **whole words**.

Mark a VR `-snapshots` entry `(conditional — only if VR baselines change)`, CI `update-baselines` regen included. `(vr-baseline-change: <what>)` is for a `git rm` only. Gate `[VR]` rejects the rest.

The `(conditional)` marker exempts an entry from the MISSING-FILE check, but only when `conditional` *opens* the parenthesized group immediately followed by `)` or a separator (`—`/`–`/`-`/`:`/`;`/`,`):

- `(conditional — Phase 4 only)` → EXEMPT
- `(conditional Phase 4 only)` → MUST_APPEAR (write the dash form to exempt)

A keyword in surrounding prose does **not** exempt — only the parenthesized group signals "this is a marker, not a description." Canonical markers: `(reference)`, `(read-only)`, `(read-only reference)`, `(verify)`, `(verification)`, `(template)`, `(no-edit)`, `(no-change)`, `(unchanged)`, `(context)`, `(conditional)`. All tokens match as **whole words** — `(filename references the affected class)` and `(the referenced file is deleted)` are **not** exempt because `references`/`referenced` are not the token `reference`. An explanatory tail inside the same parens is allowed for the non-`conditional` tokens — e.g. `(reference — pattern to mirror)`.

Gate `[CR]` in `bin/check-plan` hard-fails a must-appear entry whose annotation opens with a bare exempt word outside parentheses, such as `` `path`: reference. ``. Phase 5.0 exempts only a parenthesized marker, so that entry would hold post-plan with `MISSING-FILE:`. Wrap the word in parentheses: `` `path` (reference) `` (backlog#1830).

A bare path OR a path you annotate with a change-description is still checked; only the reference marker exempts. The `## Critical Files` section must be in **list form** (`- \`path\` (annotation)`); a markdown-table section is rejected by `bin/check-plan` gate `[F]` because a table parses to zero entries and silently voids the whole conformance check.

**VR `-snapshots` directories.** A Visual Regression baseline directory changes only when CI sees a screenshot diff and the `update-baselines` label regenerates it (`.claude/rules/playwright-tests.md`). The label is added after the PR exists, so regenerated PNGs are never in the pre-push diff that post-plan Phase 5.0 reads. Any MUST_APPEAR `-snapshots` entry therefore holds arming condition (3) and Phase 6 check 5 with `MISSING-FILE:` until CI commits baselines (a-jay85/IBL5-backlog#1277, PR 2625). PRs 3289, 3301, 3311 and 3329 held the same way after PR 2645, through a `vr-baseline-change` entry that named the CI label or a matrix row that named the directory. Gate `[VR]` in `bin/check-plan` enforces three Critical Files shapes and one matrix-row shape:

- `` `ibl5/tests/e2e/smoke/visual-regression.spec.ts-snapshots` (conditional — only if VR baselines change) `` is EXEMPT. Use it when the plan leaves baselines alone, and also when CI regenerates them through the `update-baselines` label. The regenerated PNGs land in a CI commit, so the pre-push diff cannot carry them. <!-- slop-ok -->
- `` `…-snapshots` (vr-baseline-change: deletes the contracts-hub baselines) `` is MUST_APPEAR and `[VR]` passes. Reserve it for baselines the diff itself `git rm`s. The token is absent from the canonical exempt list, so Phase 5.0 still requires the path in the diff, which a deletion satisfies. A `vr-baseline-change` line that mentions `update-baselines`, or `CI` together with `regen`/`regenerat…`, or `CI` followed by `label`, fails `[VR]`, because a CI regen can never put the path in the pre-push diff. Rewrite it in the conditional form above. <!-- slop-ok -->
- `` `…-snapshots` — VR baselines `` is MUST_APPEAR and `[VR]` fails the plan. <!-- slop-ok -->
- A Verification Matrix row whose planned test token contains `-snapshots` or ends in `.png` fails `[VR]` unless the token is directly followed by `(no-change)` or `(run-only)`. The token is the harness `_planned_token` pick: on a row with a whole `PHPUnit`, `API-test`, `E2E` or `Visual-regression` cell, the first backticked `test`/`spec`/`Test` path found scanning cells from the right. Phase 5.0 wants that token in the diff, and `MISSING:` holds the PR otherwise (PR 3289 held this way with an already-conditional Critical Files entry). Replacement shapes: for a CI regen, `` `ibl5/tests/e2e/smoke/visual-regression.spec.ts` (run-only) `` on the Visual-regression row (the spec is tracked on base, the harness exempts a tracked `(run-only)` token, gate `[RO]` accepts it); for an untouched baseline, `` `<png>` (no-change) `` (gate `[X]`); for a `git rm`, a CLI-executable row such as `git ls-files --error-unmatch <png>` exiting nonzero, which plans no test. <!-- slop-ok -->

The gate is a hard fail. Every flagged plan holds deterministically whenever VR is green, and one marker or one row rewrite clears it. The 2026-10-01 corpus scan flagged 3 of 1050 plans, all already shipped. The 2026-10-18 scan of 1109 plans found 12 plans carrying 16 unexempt snapshot or PNG matrix tokens, and 5 plans with a `vr-baseline-change` entry naming CI regeneration, every one already shipped or held.

**Glob entries.** To name a file family without listing each member, write one glob entry such as `` `bin/test-automouse-*` (conditional) ``. `bin/lib/plan-scope-conformance` counts every matching path as planned, except a `.claude/` path. Keep a glob entry `(conditional)`, because Phase 5.0's `MISSING-FILE:` check matches entries literally.

### Run-only matrix rows

**Matrix rows that only RUN an existing test** (a smoke suite as a regression check, a characterization run of a suite the PR does not edit) carry `(run-only)` right after the token's closing backtick: `` `ibl5/tests/e2e/smoke/navigation.spec.ts` (run-only) ``. Without it Phase 5.0 emits `MISSING:` for the untouched file and arming condition (3) holds. Honored on any PHPUnit / API-test / E2E / Visual-regression row, only for a path tracked on master, only when every row naming the token carries `(run-only)` or `(no-change)`; it never exempts a Critical Files entry (mark that `(reference)`). Gate `[RO]` fails a marker on a path absent from master, a path a must-appear Critical Files entry names, a row that also carries `(no-change)`, or a marker not directly after the planned token. Use `(no-change)` for an untouched Visual-regression baseline and `(run-only)` for everything else.

### Existing tests the spec forces to edit

Post-plan's scope check (`bin/lib/plan-scope-conformance`) exempts an added test path but flags an undeclared edit to an existing one by design, and the scope check reports it as scope creep. Listing the test in `## Critical Files` keeps that edit in scope.

### Phase-count guard — HTML comment mechanism

The orchestrator persists the turn-1 outline into the draft as an HTML comment. The numbered `Phase <N>` or `Step <N>` items in it **fix the plan's phase count for the remainder of the run**. A title that omits the `Phase <N>:`/`Step <N>:` prefix is not counted and silently disables the guard. There is no mid-run outline-revision escape hatch: the count is enforced mechanically by the orchestrator via `bin/check-plan --draft` before Step 5 finalize, and an excess heading is deleted or terminates the run.

### Why blockquotes are not a staleness-guard exemption

The staleness guard (`bin/check-plan-staleness`) consults cues for paths already missing on disk. A `>` blockquote is **not** a fourth safe position: quoted prose is scanned exactly like body prose, so a "Path correction" / aside callout naming a path that does not exist still reads as a vanished dependency and skips the run. This is what skipped the `e2e-axis-c-weak-assertions` plan — the plan used a blockquote to reference the path, and the guard read it as a vanished dependency. Inside a quote, use (a) (a fence works: `` > ``` ``), (b), or (c), or reword so the path is not a standalone backtick token.

A path the plan cites only to state it is **absent** — "`x/y.md` does not exist", "never existed" — is exempt via the same same-line cue mechanism as (a): the guard only consults cues for paths already missing on disk, so an absence assertion always matches reality. The `discord-pipeline-1` false positive was a `## Out of Scope` note naming a script a later PR creates — that heading is exempted as a whole section (position (c)), so the path was safe, not a skip signal.

### The seam-address story

Read the seam's address from the **serving code**, never from the shared-context artifact. The URL prefix, file path, or CLI flag your acceptance test targets MUST be confirmed at implementation time against the code that serves it — `ibl5/.htaccess` plus `ibl5/router.php` for an HTTP route, the plist template for a launchd job, the script's own argument parsing for a CLI flag. A canonical-looking table in a shared-context doc is prose, and prose drifts.

Observed incident (`ibl5/IBLbot/src/bug-bot/php-client.test.ts:37`): a shared context described the endpoints as `/api/bug-pipeline/` while the served prefix was `ibl5/api/v1/bug-pipeline/` (example). A unit test with a mocked `baseUrl` asserted the wrong prefix green. The test passed against the wrong seam. An acceptance test built from the doc faithfully reproduced the doc's bug.

### Why bin/check-plan is off-limits to the architect

Gates `[13]` (`impl_model` consistency, via `bin/lib/plan-model-consistency`), `[T]` (tier binding, via `bin/lib/plan-impl-model`) and `[S]` (Sonnet-recipe completeness) all read the frontmatter at `NR==1`. A draft's first line is always `## <section title>` and never the `---` block, which the architect cannot write (the orchestrator writes line-1 at Step 5 assembly). So every violation those gates report against a draft is unreachable from where the architect sits: no edit permitted to the architect can clear them. Re-running to chase them is an unbounded loop that burns the run without ever converging.

The prohibition is on *invoking the script*, not on the gates themselves: `[C]` (size budget), `[F]` (list-form `## Critical Files`), `[8]` (creation phrasing), and `[T]` (tier lines) remain **authoring constraints you satisfy while writing** — self-verify them by reading what you wrote.

2026-11-02: about 10 of 48 sampled architects ran or probed `bin/check-plan`. The ban is now stated in all three architect defs as well as here. A hook deny was rejected. `~/.claude/hooks/bash-guard.sh` Check 22 keys on the PreToolUse agent id, which every subagent carries, and it exempts `CLAUDE_HEADLESS=1`, which covers the `bin/plan-now` runs where architects execute. A deny that worked there would need a new non-exempt check outside the repo, shipped with no PR diff and no CI. Zero invocations in the 8 runs measured on 2026-11-02 did not justify that.

### Pre-prod exercise path — slice elaboration

Deploy-dependent behavior includes a file CI ships on merge, an applied migration, a registered daemon/cron, a new `.github/workflows/` job, and a live-service call.

When a behavior looks untestable pre-prod, **split it by slice before conceding**:

- **Logic slice**: what the artifact does when invoked — almost always exercisable on the worktree stack through a one-shot seam this plan adds if it does not exist. `bin/sim-recap-tick`'s `--dry-run --sim=N` is the shape to copy.
- **Scheduling slice**: launchd/cron actually firing on the prod box at the configured interval — intrinsic.
- **Network / credential boundary**: the real endpoint reached with the real token — intrinsic.

"The daemon can't run on my laptop" is a claim about *registration*, not about the code the daemon runs; a blanket exception spanning a whole tick feature is precisely the failure this bullet exists to stop. A slice that genuinely survives the split is a **recorded exception, not a deletion**: a line-anchored `<!-- pre-prod-exception: <slice + why> -->` marker plus a matching `## Pre-prod Exception Justification` entry naming its category (scheduling / reachability / credential).

Silence is not coverage, and "we'll see once it's live" is not a plan. Dissolving a post-merge-only row means **building the pre-prod exercise path** — never **deleting the row**.

A script whose default mode is a read-only dry-run or preview against real services (GitHub, Discord, the DB, launchd reads) needs a pre-merge matrix row where the implementation session runs that dry-run with the real default binaries (no `*_BIN` overrides) and asserts exit 0 plus the expected preview output. A harness that stubs every binary does not satisfy it. The pre-prod exception covers only the live write slice. PR #4046's `bin/bug-issues-migrate` shipped a `gh()` wrapper that recursed into itself under the default `GH_BIN=gh` (exit 139) while every stubbed test passed.

## Conditional sections

### Backlog — GitHub Issue bookkeeping

Findings live as GitHub Issues in `a-jay85/IBL5-backlog` (ADR-0121). A plan records the issues it touches in a `## Backlog issues` section, and the PR that ships the plan closes them through GitHub's cross-repo closing keyword. Nothing closes an issue at implementation time.

The earlier contract asked for an impl-time close step. It closed the issue when implementation finished, before review or merge, so an abandoned or reverted PR left a closed issue for unshipped work. A `Closes a-jay85/IBL5-backlog#N` line in the PR body closes the issue only when the PR merges into `master`. A stacked PR keeps its lines as written: GitHub retargets it to `master` when its parent merges, and the keywords fire on its own merge.

The harness reads the section. It parses it with `parse_backlog_issues` in `tools/postplan-harness/harness/planfile.py` and rewrites the body with `normalize_backlog_closes` in `tools/postplan-harness/harness/classify.py`. The normalizer strips any closing keyword the PR-copy model writes in front of a `refs` issue, so `refs` is safe for partial work.

Resolve the Issue number while authoring (`bin/backlog search "<term>"`) and write the full repo path. A bare `#N` points at IBL5's own issue N, and gate `[U]` rejects it.

### Post-merge — watcher setup procedure

When the trigger is the merge event itself, write a small trigger script, then arm a detached launchd job (the established pattern — see `bin/post-plan-now`) that polls for the merge and runs the script.

Two correctness traps the watcher MUST handle:

1. **Resolve the PR number once from the branch, then poll by number** (`gh pr view <#> --json state,mergedAt`) — never keep polling `--head <branch>`, because branch-auto-delete-on-merge makes the merge invisible and the watcher waits forever.
2. **Self-teardown on *either* terminal state** — fire the script and unload on `MERGED`, but on `CLOSED` (closed without merging) unload *without* running the script.

Artifacts live **outside** the repo (`~/.claude/…`, launchd plists) so they are worktree-exempt. Name the trigger script, the poll command, and the self-teardown in the plan. The objective is zero reliance on the user's memory/attention to execute a crucial post-merge step.

### Why the UI/UX row is NOT the pre-prod gate

The Truly-manual UI/UX row (Step 4 gate 14d) remains exactly the right output for a look-and-feel judgment. Do **not** collapse it with Step 4 gate 16, which asks a different question: does deploy-dependent *behavior* carry a pre-prod-exercisable row at all? Gate 16 never licenses dropping the row 14d forces.

If the judgment can only be rendered after *this PR's own* artifact is live on prod (a CI-deployed file, an applied migration, a registered daemon), the default is to **build the pre-prod exercise path and keep the row gating**: phrase it to run against the worktree Docker stack, CI, or the prod-clone `.github/workflows/deploy-rehearsal.yml` rehearsal. Recording it instead under a `## Post-merge verification` PR-body note plus a mechanized follow-up is a **narrow, marker-recorded exception**. It requires `<!-- pre-prod-exception: ... -->` plus `## Pre-prod Exception Justification`, and may cover only the slice that is genuinely intrinsic. Dissolving a post-merge-only row means **building** the pre-prod path, never **deleting** the row, and never as a way to shed the forced UI/UX row.

### Pre-prod testability — distinct from Verification-gap

**Verification-gap mechanization** fires on a *silent* correctness property needing a mechanical self-check. **Pre-prod testability mechanization** fires on *deploy-dependent* behavior lacking any pre-prod-exercisable row. They overlap often — when both apply, one well-scoped phase can satisfy both; say so rather than writing two phases.

**Stub-only coverage is not a pre-prod exercise path**: a suite that drives only stubs (e.g. `STUB_CREATE_THREAD_FAIL`) proves the *caller's* branch handling, never that the real call shape works. The full worked catalogue — per-artifact-class rows with their reducible/intrinsic disposals — lives in `_plan-verification.md` § Pre-prod exercise paths.

### Schema-safety — guard mechanics

The apply-time fail-closed guard MUST raise a real SQL **error**, not a warning. The runner is `mysqli::multi_query`, which halts the batch (skipping the `ALTER`) only on an erroring statement, and prod `sql_mode` is non-strict — so use a mode-independent idiom:

```sql
SELECT IF(<violation-condition>, (SELECT 1 UNION SELECT 2), 0)
```

The true branch forces ERROR 1242. **Never use** `CAST(... AS SIGNED)` or division-by-zero — these only warn under non-strict mode and do not halt the batch on prod.

The forward-bound assertion (requirement 2) is the *only* thing preventing future violations, since non-strict prod truncates rather than rejects an over-length write at runtime.

The **DatabaseIntegration test** must run under a session `sql_mode` matching prod's:

```sql
SET SESSION sql_mode = ''
```

Local/CI MariaDB is strict-by-default. A test left in strict mode would green-light a strict-only idiom (e.g. `CAST(... AS SIGNED)`) that merely *warns* on non-strict prod — passing test, unguarded prod. Under prod's mode, only the mode-independent erroring idiom from the guard passes. The DatabaseIntegration test is required-blocking on any migration PR, so a red guard-abort test holds the merge.

This applies **only** when the target shape is chosen independently of prod data; a migration whose *shape* depends on unreadable prod data is genuinely design-data-blocked. Record it as an open question in the Approach section.

### Security-surface — dischargeable taxonomy

**Dischargeable examples** — the invariant is a structural property of the code:
- A **state-free extraction**: a collaborator moved out that holds no DB handle and no actor/session identity.
- A **pure-function move**: logic relocated with no new I/O and no authorization decision.
- A **validator that never sees actor identity**: shape/range/enum checks over request parameters only.

**Irreducible examples** (encode the defense and name the surface in the Approach section):
- A check that genuinely *carries* actor identity (`$loggedInTeamID`, session, current user).
- Moving or rewriting an **authorization decision** — per-site judgment, not a structural property.
- A **new POST/form endpoint** (CSRF surface whose correctness is a live request/response property).
- A **new SQL construction site**.
- **New user-facing output rendering**.

Anything that does not clearly match a dischargeable shape is irreducible: **ambiguity resolves to irreducible.**

**Correctness trap — the test must live in a registered `<testsuite>` directory.** A test file dropped in an unregistered directory never runs, so the "Tests and Analysis" required gate stays green while the invariant is unasserted — a passing PR with an unguarded surface. If the target directory is not registered in `ibl5/phpunit.xml`, registering it is part of the phase.

The **reflection assertion** shape: in the `*Test.php` file, `$r = new \ReflectionClass(Foo::class); self::assertSame([], array_values(array_filter($r->getProperties(), static fn(\ReflectionProperty $p): bool => in_array(strtolower($p->getName()), ['db','mysqli','conn','connection','loggedinteamid','teamid','session','user','userid'], true))), 'stateless collaborator must hold no DB handle and no actor identity');` plus `$c = $r->getConstructor(); self::assertTrue($c === null || $c->getNumberOfParameters() === 0);`.

A named-but-unasserted invariant, a "stateless by inspection" note, or a reviewer's word discharges nothing; there is no prose-only path.

A **SQL-equivalent rewrite** runs its before/after corpus diff on the local DB only, because CI's seed is not live data. Its bind-list `PHPUnit` row runs in CI.

A discharge never replaces a defense — the **Security** bullet (SQL prepared statements, `CsrfGuard`, etc.) is required regardless.

## Mid-design exploration

`plan-architect` and `plan-architect-xhigh` have the `Agent` tool. `plan-architect-sonnet` does not, and must not be given it — a recipe-backed task by definition has no unresolved mid-design question, and the Sonnet architect is chosen precisely when the design is already known.

**Why the grant exists.** Before it, an unknown that surfaced *during* design could not be explored at all: the orchestrator's Step-2 fan-out is spent before the architect starts, so the architect either guessed or the orchestrator had to have guessed the architect's needs in advance. Both produce plans with soft spots the architect could see but not close.

**What it is not.** It is not a licence to delegate reading. A direct `Read`/`Grep` beats a ~17-23K-token spawn; an architect-side spawn must clear `.claude/rules/agent-tiering-detail.md` § Skip the Agent on its own merits, the same bar the orchestrator's Step-2 spawns clear.

**Budget — per actor, not per run.** The `/plan` Step-2 cap (≤2 orchestrator agents; never 3) is unchanged. The architect gets **≤1 `Explore` spawn per architect invocation**, on top of it. Run-wide ceiling: **3** (2 orchestrator + 1 architect). A per-actor cap needs no shared counter and no cross-actor bookkeeping, and 1 rather than 2 keeps the ceiling one above today's rather than doubling it — the grant's justification is *a* question that surfaced mid-design, singular.

**The bound is advisory.** Claude Code agent frontmatter offers `disallowedTools` (a denylist) and no positive allowlist, so "`Explore` only" cannot be expressed in the def. A `PreToolUse` hook on `Agent` sees only `tool_input.subagent_type` and `tool_input.model`. The spawner's identity is invisible to it, so the hook cannot scope a rule to architect-initiated spawns. Everything (`Explore` only, ≤1, foreground) rests on the def body and **is enforced by code review**. Treat a diff that widens it as a security-surface change.

## Delegation packets — delegation economics

The `Assertions:` field carries every property the phase's Verification Matrix rows assert. A sub-agent sees only the packet, so a property that stays in the matrix and never reaches the packet is a property the sub-agent will not ship. A source grep for the property name is green from birth and stays green through the exact regression it pins (the mutation statement in `_architect-contract.md`), so it never counts as running the test.

For a phase that is **genuinely verbose or parallelizable**, delegate the **whole phase loop including its own verify/regen/fixup** — the sub-agent's tool output then accumulates in *its* context and returns as one summary, keeping the orchestrator's per-turn context flat. The win is **context localization** (the orchestrator stops re-reading a growing transcript every turn) — not a flat cost-percentage. Reserve packets for phases whose moved work clearly exceeds a sub-agent's fixed startup (~15K tokens); a packet for one tiny edit costs more than it saves, so keep small phases inline.

This does **not** regress the ~15K economics: tiny sub-tier phases still stay inline because a sub-agent's fixed startup exceeds the work a one/two-edit phase moves. The rule changes only that such a phase is now *labeled* `(inline — …)` instead of left bare — zero new delegation is forced, only an explicit decision. The force applies solely to below-run-model phases whose moved work *already* clears ~15K, which the doctrine *already* says should be packets; the rule makes that latent "should" mechanically enforced.

Two past PRs were blocked by a delegate that tested one property where the plan wrote four. That incident is why each packet carries an `Assertions:` field.
A grep for the property name is green from birth, so it cannot stand in for running the test.

## Build the missing check

### Why the check is built by the planner

The orchestrator re-runs this pass at Step 4.5, so an architect who skips it is not saved by that backstop. It merely catches the miss one step later, after the whole plan is already composed without the check. Applying it at authoring time is what makes the check cheap: the mechanizing phase is written alongside the work it verifies, rather than bolted on once the phase list is frozen.

The pressure runs one way only. A gap a buildable check would close is a defect, because it spends a person's attention on something a test could have settled. Some checks stay manual: subjective taste, an irreducible security surface, an irreversible change, or a change to the merge machinery that would otherwise gate its own merge. Name the category in the Approach section and leave the row manual.

**Incident record.** Gate 15's second arm exists because PR #1753 was held on 14(b), so arm 1 never ran, and a roster-blind recap could have no-op'd in prod indefinitely with CI green. The same rule explains why a verification property goes in a matrix row: `~/claude-plans/maint-2-13-freeagency-admin-split.md` verified a namespace move with matrix rows 9, 10, 14, 30 and 43, then asked the human to confirm those same properties again at the merge button.

## Delegation packets: the `Rules:` field

### Rules field: worked examples

Always-on `.claude/rules/*.md` files (those with no `paths:` frontmatter key) load verbatim into every sub-agent, so listing one wastes the packet's budget and teaches the impl agent that the field is decorative.

A **path-scoped** rule belongs in the field when the delegate depends on it but the packet's own file edits would not match its globs:

- `linear-history-squash-merge.md` for a phase that rebases a stacked branch whose parent already merged.
- `worktree-hostname.md` for a phase that curls the app or drives a browser against the worktree stack.
- A `*-detail.md` companion whose parent rule the phase must apply in full rather than in summary.

Omit the field entirely when the phase needs nothing beyond the always-on set. An empty `Rules:` line is worse than no line: it reads as "I considered this and found nothing", which is indistinguishable from "I did not consider it".

## One-time-check tag shape

Typical single plan-time runs: a corpus diff over local transcripts, a counterfactual working-tree mutation, or one command's printed output.

The reason is 15 or more characters, free of `(`, `)`, `|` and backticks, so a reviewer can rerun the check by hand. `bin/lib/plan-matrix-assertions` skips a tagged row instead of reporting it unrealised; a malformed tag is ignored fail-closed and the row is checked. `bin/check-plan` gate `[Y]` rejects a bad shape, a tag on a non-`CLI-executable` row, and a matrix with tagged rows above one third of its rows.

Out-of-repo and post-PR rows carry the tag at write time. A `CLI-executable` row whose location cell runs only `~/`, `$HOME`, or `/tmp` paths (a scratch script under `~/claude-plans/_scripts/`, a memory file, a hook) or queries the open PR with `gh run`, `gh pr`, or `gh api` has no footprint a diff can carry, so Step 6.7 would stop on its tokens. End its What-to-verify cell with `(one-time-check: <reason>)` as you write it; `bin/check-plan` gate `[Z]` fails the plan otherwise. A command that also runs a repo `bin/` script, a repo test, `composer`, `php`, `npx`, `docker`, or `curl` is in-repo and stays untagged. Tokens that sit only inside a `Mutation:` clause (from the label to its `⇒`, sentence end, or cell end) are excluded by `bin/lib/plan-matrix-assertions` and need no tag. A token also named outside the clause is still checked.

**Bootstrap tokens.** A PR that adds a gate banning a token shape can need a matrix row that shows that same token. The row proving the new gate rejects `FUN_00401000` names `FUN_00401000`, the PR's own gate keeps that literal off every added line, and `bin/lib/plan-matrix-assertions` then reports the row unrealised, so Step 6.7 stops (`jsb-clean-room-rebuild-ibl5-freeze`, 2026-10-10). Write such a row one of two ways. When the evidence is one plan-time run, end the cell with `(one-time-check: <what was run and what it printed>)`. When a regression test pins the behavior, name the test method in backticks and describe the banned token in plain prose with no code span, for example "the FUN_ prefix followed by eight hex digits". Gate `[MT]` in `bin/check-plan` catches the two token shapes the helper can never match (a `:LINE` suffix and an orphan snapshot stem); the bootstrap case stays a note because only the PR under review knows which tokens its new gate bans.

## Column-bound literal citations

A column-bound literal is any value a recipe sends to a DB column: a seed id band, a sentinel, a code value. Copy `<sqltype>` from `ibl5/docs/schema/current-schema.sql`. A copy-verbatim recipe names only helpers the new code calls, and cites the defining source file by backticked repo path in the same `##`/`###` section. The citation shape follows the `(per <source>)` citation in `.claude/skills/post-plan/_pr-body-claims.md` § Citation rule. `bin/check-plan` gate `[L]` validates every present citation; `/plan` Step 4 gate 18 owns the presence judgment.

## Non-diff phase marker shape

Use the `**No diff:** <reason>` line for a phase whose deliverable is not a change to the tree: closing a backlog issue through the PR body, queueing a parked plan, or a post-merge step.

post-plan's Phase 6.5 condition (3) skips a marked phase and logs `NO-DIFF-PHASE` in the audit log. The marker is read only from a `## Phase N:` / `## Step N:` body, exact case, at line start (an optional `- ` bullet is fine). A fenced example, a code-span mention, or a reason under 15 characters is ignored, and the phase is checked as unmarked. `bin/check-plan` gate `[ND]` rejects those shapes at plan time.

A phase that cites only non-repo tokens (`/proc/...`, `~/...`, `origin/master`, an `owner/repo` slug, a URL route fragment) needs no marker: condition (3) treats it as uncheckable and logs `UNCHECKABLE-PHASE`. Any citation that could name a tracked file or directory, by exact path, suffix, or basename, keeps the phase checkable. So a phase that reads `bin/wt-up` without changing it still needs the marker. <!-- wt-up-ok: example token, not an instruction -->

## Context bounds rationale

The batched delivery keeps one context across its outline, body, and re-send turns, so what you read on turn 1 is still in front of you on the last turn. Re-Reading the contract re-pays ~7K tokens for text the architect already holds. Opening a `*-detail.md` companion costs ~5K tokens and changes no decision made while writing a plan. Re-reading a `$DRAFT` that grows each turn costs quadratically across the delivery.

## Post-merge rows

Tag only a row that cannot run before the merge. A row a human can perform on the open PR stays untagged, so the tag never empties the Manual-Testing window. A tagged row does not need `pre-prod-exception:` as well.

`post-merge:` and `pre-prod-exception:` are not stacked on one row because they answer different questions. The pre-prod marker answers "where does the logic get exercised before merge". The post-merge tag answers "who confirms the deployed behavior afterwards". A tagged row already concedes the second, and gate 16 still demands a CLI row for the logic slice, so the pre-prod question is settled elsewhere in the matrix.

Gate `[PM]` catches three abuse shapes:
- **Wrong type.** The tag sits on a row that is not `Truly-manual`, such as a PHPUnit row marked `post-merge: runs after deploy`. Automated rows run in CI on the open PR, so the tag has no meaning there.
- **Thin or off-vocabulary reason.** `post-merge: easier after it ships` is under the vocabulary bar. A valid reason names the dependency, for example `post-merge: launchd scheduling on the live host only fires after deploy`.
- **Look-and-feel row.** A row asking a human to judge a new layout stays a pre-merge row. That judgment can happen on the open PR, so the row stays in the Manual-Testing window.

## Durable absence checks

PR #2515 deleted the `$bgcolor2` global and proved the deletion with a plan-only negated grep in its Verification Matrix. Post-plan Phase 5.0 ran that cell once and it passed. Master then added a reader in `ibl5/modules/News/index.php` (#3080). The branch merged master, CI stayed green because News fell back to its default, and the regression shipped. The assertion existed only in `~/claude-plans/`, which no CI job reads.

The rule covers any `post-impl` `CLI-executable` row that uses a negated grep to assert that a deleted symbol, global, file, or pattern stays absent. A durable check is a PHPUnit or Playwright test under `ibl5/tests/`, a `*_test.go` file, a `bin/test-*` harness, or a CI-wired `bin/check-*` script that holds the assertion. The row runs it in its own command, outside the negated grep: the path is the command word, or an argument of a test runner such as `vendor/bin/phpunit`. A test path that is only the grep's target does not count, and neither does a path in an `echo` or a shell comment. A `vendor/bin/test-*` path is not a `bin/test-*` harness. A command segment annotated `# (one-shot)` does not count, because that annotation says the script is not CI-run. The note voids only its own segment, so a durable check elsewhere in the same cell still counts. When the absence is not worth a durable check, the row ends its "What to verify" cell with `(one-time-check: <reason>)`, and the one-third cap in gate `[Y]` still applies.

The fix is a pointer to a durable check. The gate generates nothing. The row names an in-repo check that holds the absence assertion, and gate `[AB]` in `bin/check-plan` rejects a `post-impl` `CLI-executable` row whose command is a negated grep with no durable token. Gate `[AB]` checks that the named file exists and contains the longest literal run of one grepped pattern (one per `|` alternative, with regex escapes and a trailing `$` removed). For `! grep -rq 'bgcolor2' ibl5/modules && bin/test-foo`, `bin/test-foo` (example) must contain `bgcolor2`. A `bin/` file must also be named in a workflow, or carry `# (wired in this PR)`, because gate `[G]` skips a cell that holds a `(one-shot)` note. A check the PR adds or extends cannot be read at plan time, so listing it in `## Critical Files` as a change target satisfies the gate, and post-plan Phase 5.0 then requires it in the diff. The gate reads Timing the way Phase 5.0 does, any cell matching `post-impl` in any case.

That is as far as a lint can go. It shows the check mentions the token, and it cannot show the check asserts the token is absent. A harness that greps for the token to prove it is present passes too. A bare runner such as `vendor/bin/phpunit --filter X`, `npx vitest` or `go test ./...` names no file to read, so it never counts. Name the test file instead. A harness that holds the assertion only by calling another file also fails the gate, so name the file that holds it. Auto-generating tests from matrix rows was rejected: the row is prose, and a generated test would pin the grep rather than the behaviour.

The detector is deliberately narrow. The 2026-10-20 corpus scan over `~/claude-plans/*.md` found 326 `post-impl` CLI rows with a negated grep, 251 of them without a durable token. The `grep -c ... = 0` form (140 rows) and the `test -z "$(grep ...)"` form (20 rows) were sampled and found dominated by `git diff | grep -c` diff-hygiene counts and mixed presence-and-absence checks, so they are out of scope for the gate. Docs-only negated greps (about 51 of the 251) are in scope: a wording-absence check regresses the same way a symbol-absence check does, and the opt-out tag costs one clause.

## Parser tool naming

The contract bullet **Name the parser tool** exists because four plans patched a hand-rolled shell, argv or secret parser and never weighed an off-the-shelf one: `discord-dm-detector-arith-bypass-1970`, `plan-row-xargs-ci-needs-1972`, `perm-check-quoted-flags-1998` and `claude-cli-gate-quoting-gaps-2061`. Two later plans did weigh one and shipped on it: `plan-row-xargs-parser-1972` (`shlex`, `getopt`) and `harness-redact-public-posts-gitleaks-2110` (`gitleaks`).

The word "parse" makes a poor trigger. On 2026-12-06 it flagged 105 to 195 of 1912 plans and caught none of the four. The four plans name the parser artifact instead: a shell lexer, a quote-removal helper, dequoted argv, xargs patterns, or the file that holds the parser.

Gate `[PT]` in `bin/check-plan` scans each `## Phase N` or `## Step N` section, heading line included and fenced blocks skipped. It fires when the section matches a trigger phrase or cites `bin/check-claude-cli-invocation` or `external_scope.py`, and the section names none of `shlex`, `getopt`, `argparse`, `gitleaks`, `shfmt`, `bashlex`, `detect-secrets` or `trufflehog` and carries no `**Parser tool:**` or `**No standard tool:**` line. `bin/check-pipefail-grep-q` stays off the file list because most plans cite it only as a lint to run.

The gate has two tiers. The rule set hard-fail for a backtest with at most one false positive and warn above that, and each tier is held to it separately. The narrow tier fails the plan. It covers a lexer, tokenizer or splitter, an option or flag parser, dequoting, quote removal, quoting gaps, `xargs forms`, and a secret detector, scanner or redactor. The wide tier warns. It holds every other trigger, both cited parser files, a trigger that appears only in a table row, and a phase with a `**No diff:**` line. `bin/check-plan --print-parser-tool-hits <plan>` prints the hits for one plan and adds a third field, the hard-fail trigger, when the phase would fail.

Backtest on 2026-12-06 with the shipped gate: 42 of 1915 plans flagged, 4 of 4 bad plans, 1 of 2 good plans. The good-plan hit is `plan-row-xargs-parser-1972` Phase 3, which matched `xargs regex` and names no tool in that phase, though its Phase 2 names `shlex` and `getopt`. No regex changed, per the phase-level satisfier choice. The 42 include this plan, `plan-parser-tool-rule`, whose phases quote the triggers.

Classification on 2026-12-24 over 4101 plans: 42 plans flagged with 63 phase hits, 33 true and 30 false. The path trigger alone gave 16 false hits against 13 true ones, so failing on the whole set was ruled out. The narrow tier gives 17 hits, 16 true and 1 false. The false one is `ci-checks-green-stuck-in-progress` Phase 2, which only mentions an existing flag parser. The trigger words were picked from these same 63 hits, so the count is in-sample and a new plan may still hit a false positive. The way out is one `**No standard tool:**` line. The narrow tier fails two of the four bad plans, `plan-row-xargs-ci-needs-1972` and `perm-check-quoted-flags-1998`. The other two still warn. `plan-row-xargs-parser-1972` Phase 3 matched `xargs regex`, which stays a warning. Resolved in [backlog#2279](https://github.com/a-jay85/IBL5-backlog/issues/2279).

## Outcome and Proof lines

The plan carries `## Outcome` with one `**Outcome:** <who does what> and <the result they get>` line in the owner's words. A line about looks fails; a looks question goes in its own row. The same section carries one `**Proof:**` line naming the test that proves the Outcome line in backticks, such as `` `bin/test-foo` case `bar` `` or `` `tests/test_x.py::test_y` ``, and a Verification Matrix row runs that test. When no automated test can prove it, write `**Proof:** no automated test: <reason>` and the Approach section says why none can be built. The slim reviewer holds that PR by reporting the line as `important`. Post-plan copies both lines into the PR body, and the slim reviewer checks the named test.

When any phase changes a file in the private jsb-native repo, write `**jsb-native commit:** pending` on its own line below the `**Proof:**` line. The session that lands the jsb-native half replaces `pending` with the 40-hex main commit. Post-plan holds the IBL5 PR until it does (`.claude/rules/workflow-continuity-detail.md` § jsb-native landing flow).

When the plan changes what a button, form or admin step does, the Proof line names an E2E test that presses the control and checks what was saved. The matrix may hold refusal rows too, but a refusal test is never the proof. A phase also presses the control on a worktree stack loaded with real data and fixes what breaks (`.claude/rules/press-the-button.md`).
