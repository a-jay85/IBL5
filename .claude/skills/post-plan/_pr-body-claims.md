---
description: "PR body authoring rules: version/baseline citations must name their source file; external-state claims must carry a link or command output; negative-claim bullets must be re-read after every commit; coordinate citations (file:line, backlog row IDs) must be re-verified after every commit; Summary sentences about a touched file must be re-read; measured values must update the body in the same phase; test counts must come from a measurement and name their unit; departures from plan-exact content must be declared; backlog closing keywords come from the plan via the shared normalizer snippet; every body carries one Merge danger line whose Door is mechanically derived and never lowered below that floor, with a Self-governing segment for arming-path and gate-removed changes; an advisory How to revert line follows it; a Removed guards block lists every flagged guard removal with a one-line reason; pr-copy writes no exact count its packet does not show; a body names edited items and never tallies them by hand; an Unplanned change reasons section gives each unplanned path a one-line reason and never declares scope; a step the owner takes after merge is a ## After merge row, never prose, copied from the plan verbatim through the end marker."
last_verified: 2026-12-02
---

# PR Body Claims

## Citation rule

When a PR body states a **version string** (`v2 → v3`, `@v3`), a **numeric baseline**
(`147 call sites`), or an **`X → Y` figure**, name the **authoritative source file**
inline, e.g. ``147 → 134 call sites (per `ibl5/phpstan-baseline.neon`)``.

Uncited claims silently stale. Trigger: L43 (2026-09-02, PR #2059).

| Claim type | Citation form |
|---|---|
| Version string | ``(per `.github/workflows/security.yml` (example) line N)`` |
| Numeric baseline | ``(per `ibl5/phpstan-baseline.neon`)`` |
| `X → Y` figure | ``(per `ibl5/phpstan-baseline.neon`: N sites)`` |
| ADR frozen section rewritten | See `.claude/rules/adr-append-only.md` |

Governs the **claim** (citation present), not whether the figure is correct.
Applies to human-authored and autonomous-loop PR bodies alike.
**Headless:** applies. Automouse and `/post-plan` PR bodies must include inline citations.

## Negative-claim re-check rule

A "What is NOT in this PR" bullet is a claim about the **final** diff. The diff as it stood
when you wrote the body does not count. Any commit that lands after the body is written can
falsify it silently.

**Before opening or updating a PR, and again after every commit pushed to an open PR, re-read
every bullet under `## What is NOT in this PR` (or any equivalent residual / out-of-scope /
follow-up list) and confirm the diff still does not contain it.**

The trigger is the **commit**, not PR-open. The failure mode is ordered: body written →
remediation commit lands a plan deliverable → body is now false, and nothing re-reads it.
A `/post-plan` remediation commit is the highest-risk moment, because remediation exists
precisely to close a gap the body may have already described as still open.

Delete or rewrite any bullet the diff has overtaken. Do not leave it standing with a
softening qualifier. A residual entry that is no longer residual misreports scope to
reviewers and poisons the post-merge audit trail.

Trigger: E46, PR #2077.

| What just happened | What to do with the negative-claim list |
|---|---|
| Remediation commit landed a plan deliverable | Re-read every bullet; delete each one the deliverable satisfies |
| Any commit pushed to an open PR | Re-read the list against the new diff before considering the push done |
| Body written and no commit since | Nothing to do. The list still describes the diff it was written against |
| A bullet is now only *partly* true | Rewrite it to name the residual precisely; never leave the original wording |

This rule governs the **claim** and leaves scope alone. Deliberately leaving work out of a PR is
fine and normal. Say so accurately. The defect is a stale absence assertion.

Applies to any residual / out-of-scope / follow-up list under any heading wording, including
the literal string "What is NOT in this PR".

**Headless.** Applies: an automouse or `/post-plan` run authoring a PR body performs the same
re-read; there is no human in the loop to catch the stale bullet later.

## Coordinate-citation re-check rule

A PR body that cites a coordinate points at a spot that later commits can move. Coordinates are a `path:line` or `path:start-end` reference and a backlog row or entry ID such as `(see L51)`. A commit that adds or removes lines above the cited spot shifts the line numbers. A commit that renumbers backlog rows changes the IDs. Nothing recomputes the body, so it keeps the stale number.

After every commit pushed to an open PR, re-verify each coordinate the body cites in a file that commit touched. Open the file at the PR head and confirm the cited line still holds what the prose says it holds. Update the number, or replace it with a symbol or heading anchor that does not drift.

| What the commit did | What to do |
|---|---|
| Touched a file the body cites by line | Re-read each cited line at the new head; fix any that moved |
| Renumbered or renamed backlog rows | Re-check every row ID the body and any archive cross-reference cite |
| Touched no cited file | Nothing to do |

Prefer a function name or heading over a line number when the prose allows it. A symbol survives a rebase and a line number does not.

This rule has no mechanical check. Prose numbers are free-form, and a scan for `:<N>` would flag too many honest lines. Trigger: L59, PR #2083 (row IDs `L51`/`L52` and `push.sh:55` cited after a later commit moved them).

**Headless.** Applies: an automouse or `/post-plan` remediation commit re-verifies the body's coordinates before the push is done.

## Summary re-check rule

The `## Summary` makes claims about files the diff touches. A commit pushed after the body was written can change one of those files and make a Summary sentence false. Nothing re-reads the Summary.

After every commit pushed to an open PR, check whether the commit touched a file the `## Summary` names. If it did, re-read each Summary sentence about that file against the new diff. Fix any sentence that is no longer true.

| What the commit did | What to do |
|---|---|
| Touched a file the Summary names | Re-read the Summary sentences about that file; rewrite any the diff overtook |
| Touched no file the Summary names | Nothing to do |

Trigger: L70, PR #2131.

**Headless.** Applies: an automouse or `/post-plan` post-review commit re-reads the Summary before the push is done.

## Measured-value rule

When a plan phase measures a value that the PR body also states, update the PR body in that same phase. Values include counts, sizes, and durations. Write the measured figure and name it as measured, for example "626 rows (measured by the dry run; the planning estimate was ~772)". Recording the figure only in the archive leaves the body with the stale planning estimate.

Trigger: L51, PR #2108 (dry-run blast radius measured at ~626, body kept the ~772 estimate).

**Headless.** Applies: the phase that takes the measurement edits the body before the phase closes.

## Exact-content deviation rule

A plan can mark content as exact or verbatim. When the diff drops, compresses, or rewrites that content, the PR body declares the deviation in its scope section. Give each deviation one line with the reason, for example "`rule.md` is ~1.2 KB, not the plan's ~4.5 KB recipe; the examples section was dropped to fit the byte budget." An undeclared departure reads as a faithful copy of the recipe.

Trigger: L71, PR #2131 (rule doc compressed to ~1.2 KB against a ~4.5 KB exact-content recipe, one section dropped, body silent).

**Headless.** Applies: an autonomous implementation that departs from an exact recipe states the departure in the body it authors.

## External-state evidence rule

Some PR-body claims describe the world outside the diff. A service is running. A launchd job is registered. A cron entry is scheduled. A GitHub Actions run passed. A migration is applied on prod. The diff cannot prove any of these, so the reviewer has only your word for them.

Every such claim carries its evidence inline, in one of two forms:

- **Link.** A URL the reviewer can open: the Actions run, the deploy log, the PR check.
- **Command output.** The command you ran and the output line that shows the state, in a code span or fenced block. For example, `launchctl list | grep <label>` followed by the line it printed.

If you cannot produce the evidence, drop the claim. Describe what the PR changes, and name the command a reviewer runs after merge to confirm the state: "After merge, `launchctl list | grep <label>` shows the job." A present-tense external-state claim with no evidence is a fabricated claim, and the reviewer treats it as one.

A step the owner takes after merge is a ## After merge row, never prose. The harness copies the plan's rows into the body. When the skill engine writes the body itself, copy the plan's ## After merge section verbatim through <!-- after-merge:end -->, and write manual in place of any auto:mac tag whose step script is absent from the worktree. A row whose only action is editing files under ~/.claude/projects/-Users-ajaynicolas-GitHub-IBL5/memory/ takes [auto:mac agent-row] and names that path; other judgment rows stay [manual]. bin/check-post-merge-recipe fails a body that asks for an after-merge step and carries no row.

This rule has no mechanical check. The claims it covers are free-form prose, and the same phrases appear in design descriptions and quoted plans, so a pattern match would flag too many honest lines. The diff is the record of which files changed, so never list changed files by hand. The `<!-- merge-digest:begin -->` block at the top of the body is runner-owned: it mirrors the sticky verdict, so never edit it by hand.

## Unseen-count rule

The harness's pr-copy call writes no exact count (tests, cases, call sites, files, functions, rows) that its input packet does not show, and it claims only what the diff shows. When the number is not in front of it, it describes the change in words. The Phase 5.5 fidelity review's check 4 is the body-vs-diff gate for every count that reaches the body. `body_numbers.py` still corrects file, line, migration and ADR numbers and adds the test-count note described below.

**Headless.** Applies: the prompt rule runs on every harness pr-copy call.

## Edit-count rule

A PR body names the edited items and states no count of them. Do not write how many existing assertions, tests, cases, checks, call sites, files or lines a change updated, changed or added, even when the diff shows every one of them. A hand tally of visible edits is still a hand tally. Write `updates the run_ln ordering, R-10 wording and L-7 probe assertions` in place of `two existing assertions were updated`. A number that is the subject of the change stays allowed: a threshold value the diff sets, or a row count from a query the plan asks for.

This rule narrows the Unseen-count rule above, which allows a count the packet shows. It leaves the Test-count claims rule below intact: a count of tests added, copied from a runner summary line or a diff grep and placed beside its one backticked test file, is a measurement and stays legal. Check 4 of the Phase 5.5 fidelity review keeps blocking a count the diff contradicts.

The harness enforces both halves. The pr-copy prompt's `EDIT COUNTS:` clause carries the rule. `strip_edit_counts` in `body_numbers.py` then drops the number from a plural count of modified items outside the protected blocks, so `Two existing assertions were updated` becomes `Existing assertions were updated`. It leaves counts of added items, files and lines to the grounded checks. It only drops a number in two positions, and it reads a hard-wrapped line together with the lines before it. The first is `_SENTENCE_START`: the number opens the text, a bullet or numbered item, or follows `.`, `!`, `?` or `:` and whitespace. Punctuation after a number label does not count, and neither does a period after a token of up to three letters or a listed longer abbreviation, so `Row 3: two tests were updated` and `No. 2 tests were updated` stay as written. A lowercase number word after `.`, `!` or `?` also stays. The second is after `and`, `but`, `the`, `these` or `those` when that word opens a clause, meaning it follows a sentence start, `,` or `;`. Any other position keeps the number, so `Just two tests were changed`, `Two out of the 3 tests were updated`, `All but two tests were changed` and `Phases 4 and 5 checks were updated` stay as written. Text inside a code span, a fenced block (backtick or `~~~`), double quotes, a blockquote line (a line that starts with `>`) or an HTML comment also stays, and so does a number of four or more digits. The prompt clause still applies to those sentences.

Trigger: #3694 (the body said two existing assertions were updated, the diff changed three, and check 4 held the PR).

**Headless.** Applies: the pr-copy prompt clause and the body-pass strip run on every harness run, and a `/post-plan` skill run that writes the body itself follows the rule directly.

## Test-count claims rule

A PR body that says how many tests a change adds takes the number from a measurement and names its unit. Do not count test functions by hand. Copy the count from the runner's own summary line (`N passed` from pytest, `Tests: N` from PHPUnit, the total a `bin/test-*` harness prints) or from a grep of the diff for the declarations you added. Say which unit the number counts: tests the diff adds, or the file's total after the change. Put the number in the same bullet as the one test file it describes, with the path in backticks, so the harness can check it.

The post-plan harness checks these claims in `body_numbers.py`. It checks a claim when the claim's line backticks exactly one test file whose declarations it can count: PHPUnit `test*` methods and `#[Test]` methods, pytest `def test_*`, vitest and Playwright `it(` and `test(`, Go `func Test*`, and `bin/test-*` harnesses that define `case_*()` functions. The claim passes when it equals the declarations the diff adds to that file or the file's total. A claim that matches neither gets a `[harness: measured A added / T total in <path>]` note beside it in the body, and the run logs a finding. The harness never rewrites the number. A claim it cannot ground stays as written with no note. That covers a line naming two test files, a `bin/test-*` harness with no `case_*()` functions or with lettered sub-cases such as `case_5a`, and a count of assertions.

Trigger: backlog#1060 (a scan of 23 merged PR bodies with test counts found 5 whose number disagreed with the declarations the diff added).

**Headless.** Applies: an automouse or `/post-plan` run that writes a test count into a PR body takes it from a test run or a diff grep in the same session.

## Merge danger rule

Every `/post-plan` PR body carries exactly one Merge danger line. It starts at the beginning of a line and can sit anywhere in the body:

```
**Merge danger:** Door: one-way · Blast radius: external · Why: <one line, 20-200 chars>
```

`Door` is `one-way` or `two-way`. `Blast radius` is one of `localized`, `module`, `site-wide`, or `external`. The separator is ` · ` (U+00B7), and the three keys appear in that order. One optional segment, ` · Self-governing: yes`, sits between Blast radius and Why. It is present only when its value is `yes`. Any other value, or the segment inside Why, makes the line malformed. A body with no such line, or with two or more, is malformed. A quoted example inside a code fence counts as a line. The parser is `parse_merge_danger` in `tools/postplan-harness/harness/merge_danger.py`. Its Phase 6.5 shell twin is `pr_merge_danger_hold` in `bin/lib/pr-armable.sh`. Change both together.

`/post-plan` Phase 2 injects the line mechanically, through `render_merge_danger` in the same module. The LLM writes a whole line and the runner keeps only what raises. In Phase 2 an LLM `one-way` above the floor survives only when its `Why` names a concrete effect a `git revert` cannot undo, matched by `_IRREVERSIBLE_RE` in `merge_danger.py`: dropped or deleted data, a truncated or renamed column, an overwritten value, a sent message, a prod sync. Add-only migrations are two-way. A destructive migration whose revert `tools/postplan-harness/harness/migration_revert_proof.py` proves is two-way too, because a revert deploy runs its paired down SQL (PR #3889). The proof refuses any table site code writes after merge, so today no migration qualifies. An LLM raise above that floor still survives under the same bar. Phase 2 saves the line it wrote under the harness state dir. A later phase (6, 6.5, 5.5 or 7) whose round-start line equals the saved line owns it, so it re-judges the newest LLM line with the Phase 2 bar and may lower the Door to the floor. Any other later phase is raise-only. A round-start line that differs from the saved one means a human edited it, so the harness leaves a tombstone and stays raise-only for the rest of the PR's life. A human editing the body may raise `Door` to `one-way` or widen `Blast radius`. Lowering a mechanical `one-way` is never allowed. Phase 6.5 re-checks a two-way body against the diff at arm time, so a hand-lowered Door or a stripped Self-governing segment still holds. The derivation in Phase 2 is the floor. For a mechanical `one-way` or a mechanical Self-governing segment the `Why` reads `mechanical: <triggers>. <LLM words>`; a later phase strips that prefix before recomposing, so the line is stable across re-application.

Any one of these triggers forces `Door: one-way`:

- Destructive migration. A changed `ibl5/migrations/*.sql` whose added lines match `armable.DESTRUCTIVE_SQL` after `strip_added_sql_comments` in `tools/postplan-harness/harness/sql_comments.py` has blanked SQL comments (`-- `, `#`, `/* */`). Strings pass through verbatim, and an unterminated block or quote is matched raw, so ambiguity fails closed. Condition (9) runs the same regex over `filter_diff` output, which carries no migration section, so comment stripping does not change it. The `-- destructive-migration[trigger]:` bypass marker satisfies `bin/check-destructive-migrations` but does not lower the door, because a bypassed destructive migration is still irreversible. That CI gate keeps its own tokenizer in `bin/lib/destructive-migration-scan.py`. The trigger skips a diff in which `prove_revertible` proves every up migration and every down file pairs with one of them. A proof needs all of: the PR adds the up file; a `<stem>.down.sql` exists beside it; its `-- restores:` line names every table the up file writes; the down file holds DML only; each TRUNCATE, DELETE, UPDATE, REPLACE or upsert in the up file comes after a backup copy of its table, made by an unfiltered `SELECT *` into a table the migration creates without `IF NOT EXISTS`; the down file inserts each such table back from its whole backup, with nothing after `FROM <backup>`; every table the up file writes, the `-- restores:` line names, or the down file writes is in `SITE_STATIC_TABLES`; and `testEveryPairedMigrationRoundTrips` is still on the branch. `SITE_STATIC_TABLES` lists tables no page, script, cron job or JSB import writes after merge. Reloading a backup into any other table deletes or overwrites every row written since merge, so the proof reports `site-writes:<tables>`. The list ships empty, and a test pins it empty. Only the owner adds a table. The module is a replay-guard arming path, so that edit sets Self-governing and holds the PR. A down statement that is not one plain single-table INSERT, REPLACE, DELETE or UPDATE reports `down-unparseable`. A TRUNCATE in the down file reports `down-not-dml`, because MariaDB treats TRUNCATE as DDL and commits implicitly. Whether that test passed is left to the required CI checks. A dropped or renamed table or column, an `INTO OUTFILE` or `LOAD DATA` statement, a `DELIMITER` block, an unterminated quote, or any statement the module does not recognize leaves the migration unproven, and then every migration path in the diff keeps the trigger.
- Prod external state. Any diff touching `.github/workflows/promote-to-production.yml`, or a diff of `bin/db-sync-prod` whose changed lines can change what is synced. Such a line names a prod connection (`REMOTE_*`, `remote_query`, `remote_dump`, `mariadb-dump`, `mysqldump`, `ssh`, `scp`, `rsync`, `curl`, `wget`, `--ignore-table`, a `-h` or `--host` flag), names a table-list variable (`GEN_RE`, `PRESERVE_RE`, `ALL_TABLES`, `REGULAR_TABLES`, `GENERATED_TABLES`, `IGNORE_ARGS`, `PRESERVE_EXISTING`, `_kept_gen`), or assigns `PRESERVE_TABLES`. A line counts when any line of its backslash-continued command does, or when the opening line of the multi-line quoted string it sits in does. A hunk that starts inside such a string, with the opening line out of view, fires. A comment, blank or indentation edit, the here-string rewrite of `echo "$v" | grep`, and a local-container command such as `db_cmd "$DB_CONTAINER" ...` stay two-way. The keep-list data file `bin/db-sync-preserve-tables.txt` is not a trigger, because `bin/db-sync-prod` validates every name and aborts on a bad list, so a list-only diff derives a two-way door.
- Outbound notification senders. Every diff of `bin/discord-dm` fires on the path alone, including comment, blank and indentation edits. A diff of a file under `.github/actions/notify-discord/` or `ibl5/classes/Mail/` fires when it changes a code line. Comment, blank and indentation edits under those two folders stay two-way. A `#!` line and a PHP `#[` attribute count as code, and a `.md` file under those folders never fires. A delete, a rename to or from one of these paths, or a diff section the harness cannot read fires the trigger. These can reach a GM, and a sent message cannot be recalled. A `.github/workflows/*.yml` edit that changes when or what a workflow posts is two-way. Workflow alerts go to #dev, #merged and #reviews, which only the owner reads.

A one-way Door means an effect `git revert` cannot undo: lost data, a prod sync or other prod external state, or a message sent to a GM. A proven destructive migration is not such an effect, because the revert deploy restores tables that no site code wrote since merge.

Trigger 1 also reads `.php` migrations and `DELETE` statements. A `.php` file under `ibl5/migrations/` is matched raw, comments included, and no down file can prove it, so a destructive one stays one-way. A `DELETE` in any migration is destructive unless its target is a table listed below. A multi-table `DELETE`, or a target the harness cannot read (an interpolated or schema-qualified name), counts as destructive. An FK's `ON DELETE` clause and a trigger's `AFTER DELETE` are not `DELETE` statements.

The raise bar refuses a one-way `Why` whose only cited loss is rows of a table listed below, or an alert to #dev, #merged or #reviews. A delete-and-rebuild of a listed table is two-way, because its refresh step rebuilds the rows from source data. A schema change (DROP, ALTER, RENAME) on a listed table stays one-way. `REBUILDABLE_TABLES` in `tools/postplan-harness/harness/rebuildable.py` holds the list, and a test keeps this block equal to it:

<!-- rebuildable-tables:begin -->
- `ibl_hist` (rebuilt by `RefreshIblHistStep`)
- `ibl_playoff_series_results` (rebuilt by `RefreshPlayoffSeriesResultsStep`)
- `ibl_team_season_records` (rebuilt by `RefreshTeamSeasonRecordsStep`)
<!-- rebuildable-tables:end -->

A backup table plus an undo script does not make a change two-way when reverting the merge still breaks the code.

Either of these triggers adds the Self-governing segment and leaves the Door alone:

- Self-governing merge machinery. A diff touching a path in `_ARMING_PATHS` in `harness/gate_backtest.py`. The tuple names the files that decide or perform auto-merge arming: the arming conditions (`harness/armable.py`, `bin/lib/pr-armable.sh`, `harness/labels.py`), the second-review seat, the fidelity and plan parsers, the two signoff classifiers, the merge-danger floor and its helpers (`harness/merge_danger.py`, `harness/workflow_scope.py`, `harness/external_scope.py`, `harness/sql_comments.py`, `harness/rebuildable.py`, `harness/arming_replay.py`, `harness/gate_backtest.py`), and the re-arm path (`bin/text-hold-recheck` and its two workflows). `tests/test_arming_paths_drift.py` fails when `armable.py` or `merge_danger.py` imports a harness module missing from both the tuple and its helper allowlist. This is the bootstrap hazard.
  When every arming-path trigger is a Python file under `harness/`, the arming replay (ADR-0246) drops the segment if no corpus decision loosens, and the Why leads with `replay cleared arming-path (…)`, `replay kept arming-path (…)`, or `replay not run (…)`.
- Gate removal. Any `detect_gate_changes` result whose state is `removed`: a deleted `bin/check-*`, lib gate, CI workflow, or arming path.

An LLM cannot add the segment in Phase 2. A human may add it in a later phase, and nobody may remove a mechanical one.

An edited `bin/check-*`, `bin/lib/*`, or `.github/workflows/*.yml` stays two-way with `Blast radius: site-wide`. Condition (17) gate-backtest already holds the edits that flip past verdicts. On the 100 newest merged PRs (2026-10-11), these triggers hold 2 of 100 from paths alone: #3050 one-way for an edit under `.github/actions/notify-discord/`, and #3114 Self-governing for an arming path. #3058 edited only workflow send lines, so it now derives two-way. Treating every gate edit as one-way would have marked 38 of 100. That count takes any PR touching `.github/workflows/`, `bin/check-*`, `bin/lib/`, `.claude/hooks/` (example), or `tools/postplan-harness/harness/`.

Blast radius is a mechanical floor too. The LLM or a human may widen it and never narrow it. It is `external` when a prod-external or notification trigger hit. It is `site-wide` when any gate, migration, workflow, arming path, `ibl5/.htaccess`, `ibl5/router.php`, or `ibl5/composer.json` changed. It is `localized` when at most 3 files changed and all share one parent directory. It is `module` when every path shares one module root: `ibl5/classes/<X>`, `ibl5/modules/<X>`, `tools/<X>`, or else the first path component. Anything else is `site-wide`.

Phase 6.5 condition (18) refuses to arm when `Door: one-way`, when the line carries the Self-governing segment, when the line is missing or malformed, or when the body cannot be read. Its state names `ONE-WAY` when both signals are present. The merge digest DM opens a one-way merge with a `!! ONE-WAY DOOR` line and a Self-governing merge with a `!! SELF-GOVERNING: owner sign-off required` line. It shortens the DM for any other two-way localized merge. Review depth reads `deep` for any line carrying `Self-governing:`. The harness body check marks a body without one well-formed line as degraded, which also holds arming.

Trigger: backlog#1438.

**Headless.** Applies: yes. The line is injected and validated mechanically; the only LLM input is the Why text.

## Removed guards rule

When `bin/lib/deleted-guards` flags a guard the diff removes (a `try`/`catch`, an `*_exists` check, a lock, an early null return, a shell `command -v`/`flock`/`|| true`/`trap`/`set -e`, a Python `try`/`isinstance`/`is None` return), the body carries one marker-delimited block:

```
<!-- removed-guards:begin -->
## Removed guards
The deleted-guard check flagged these removals. Each needs a one-line reason, or auto-merge holds.
- `<kind>@<path>#<hash8>` — Reason: <one line>
  removed: `<normalized removed line>`
<!-- removed-guards:end -->
```

The key is `<kind>@<path>#<first 8 hex of sha1(normalized line)>`, copied from the detector output. A Reason is substantive at 15 or more characters after trimming, and is never `none`, `n/a`, `tbd`, `todo`, `unknown`, `no reason`, all dashes, all dots, or a `<...>` placeholder. A key with no reason renders `<one-line reason required>`, which fails that test. The impl session writes reasons to `$(git rev-parse --absolute-git-dir)/removed-guards-reasons.tsv`, one `<key>\t<reason>` per line, and the body render reads them from there. A removal named in the plan's `### Intended removals` prints as `INTENDED` and needs no body bullet.

Phase 6.5 condition (20) re-runs the detector on the realized diff at arm time and checks every flagged key against this block, so deleting the block holds the PR (`UNLISTED`). An unjustified key, an unbalanced or duplicated marker pair, a detector error, or an unreadable body also holds.

**Headless.** Applies: yes. The block is rendered mechanically; the only LLM input is each Reason.

## How to revert rule

Directly after the Merge danger line, the body carries one advisory `**How to revert:**` line. It says in one line how to undo the merge.

- A normal change reads: Open a PR with `git revert <merge-sha>`.
- A diff touching a migration (`ibl5/migrations/*.sql`) adds a step: write a new migration that undoes the schema change, since git revert does not roll back an applied migration. The harness prints this step for every migration diff and does not check for a paired down file. When a down file exists, a revert deploy runs the down SQL automatically (PR #3889), so the reader can skip the step. Without a down file, the new migration is needed.
- A diff touching the prod sync (`bin/db-sync-prod` or `.github/workflows/promote-to-production.yml`) adds a step: rerun the previous prod sync or promotion.
- A diff touching config (`ibl5/.htaccess`, `ibl5/composer.json`, or any `.github/workflows/*.yml`) adds a step: confirm the deploy picked up the restored config.

The LLM writes the line in Phase 2. The harness module `tools/postplan-harness/harness/how_to_revert.py` keeps exactly one line after Merge danger. It swaps in the mechanical line when the LLM line is missing or shorter than 12 characters, and whenever the diff touches one of the paths above.

The line is advisory. A body without it gets no finding and no hold, and the body check stays clean. No Phase 6.5 condition, shell reader, or digest reads it. Bodies written before this rule carry no line, and nothing flags them.

**Headless.** Applies: yes. The runner writes the line mechanically when the LLM line is unusable.

## Backlog issue references

A bare `#N` autolinks to IBL5's own PR or issue N. Backlog issues live in a different repo,
so cite them as `a-jay85/IBL5-backlog#N`. In prose, write `backlog issue a-jay85/IBL5-backlog#160`.
Use bare `#N` only for IBL5 PRs and issues.

### Closing keywords

The plan's backlog bullets decide which backlog issues this PR closes. Post-plan collects them
from the whole plan outside fenced code blocks, so a bullet counts in the `## Backlog issues`
section or in any phase body, including a bookkeeping-only phase. Only a bullet that starts with
`closes` or `refs` and names the full `a-jay85/IBL5-backlog` path counts. A mention in prose, an
inline code span, or a blockquote closes nothing. A `closes` bullet becomes a
`Closes a-jay85/IBL5-backlog#N` line in the PR body, and GitHub closes that issue when the PR
merges into `master`. A `refs` bullet gets a plain `a-jay85/IBL5-backlog#N` link with no closing
keyword. When one issue appears as both kinds, `closes` wins.

Do not hand-write these lines. Write the composed body to a file, then run the snippet below
before every `gh pr create --body-file` and every `gh pr edit --body-file`. It calls the same
functions the post-plan harness runs (`parse_backlog_issues` and `normalize_backlog_closes`
under `tools/postplan-harness/harness/`), so both engines emit identical lines.

<!-- backlog-closes-snippet:start -->
```bash
BODY_FILE="${BODY_FILE:?set BODY_FILE to the composed PR body file}"
PLAN="${PLAN:-$(bash -c 'source "$(git rev-parse --show-toplevel)/bin/lib/plan-resolve.sh"; resolve_plan_file; printf %s "$PLAN_FILE"')}"
PYTHONPATH="$(git rev-parse --show-toplevel)/tools/postplan-harness" \
  python3 - "$PLAN" "$BODY_FILE" <<'PY'
import os, sys
from harness.planfile import parse_backlog_issues
from harness.classify import normalize_backlog_closes
plan, body_path = sys.argv[1], sys.argv[2]
content = open(plan).read() if os.path.exists(plan) else ""
issues = parse_backlog_issues(content)
with open(body_path) as fh:
    body = fh.read()
out = normalize_backlog_closes(body, [n for k, n in issues if k == "closes"],
                               [n for k, n in issues if k == "refs"])
with open(body_path, "w") as fh:
    fh.write(out)
PY
```
<!-- backlog-closes-snippet:end -->

What the snippet guarantees:

- **No plan record.** With no plan file, or a plan with no backlog bullets, the body stays byte-for-byte
  as written. A `Closes a-jay85/IBL5-backlog#N` line already in the body (carried from a commit
  message) stays, and nothing new is added. Close an issue only when something names it.
- **Partial work.** A closing keyword (`Closes`, `Fixes`, `Resolves`, in any tense) in front of a
  `refs` issue is removed, leaving the plain link.
- **Full repo path.** Every line it writes carries `a-jay85/IBL5-backlog`. A hand-written `Closes #N`
  would target IBL5 issue N, so never write one.
- **Stacked PRs.** GitHub ignores closing keywords while a PR's base is a parent branch. When the
  parent merges, GitHub retargets the child to `master`, and the keywords fire when the child
  merges. Keep the lines as they are.

## Declared scope

A `## Declared scope` section lists paths this PR edits on purpose that the plan names nowhere: in neither its `## Critical Files` section nor a Verification Matrix test path. Any directory counts. Phase 5.0's diff→plan conformance check (`bin/lib/plan-scope-conformance`) reads this section and dismisses every path it finds there. One path per bullet, backticked or bare, repo-root-relative. A token of two or more segments ending in `/` (for example `ibl5/classes/Foo/` (example)) declares every path below it; a one-segment token such as `ibl5/` declares nothing.

```markdown
## Declared scope

- `.claude/rules/doc-freshness.md` (frontmatter bump forced by the on-touch rule)
- `.claude/agents/sonnet-5-5.md` (tool list corrected while adjacent)
- `ibl5/classes/Updater/ScheduleUpdater.php` (Playoffs-phase guard added while fixing the schedule import)
```

The extraction is section-bounded. It starts at the `## Declared scope` heading and stops at the next `## ` heading, so a path mentioned elsewhere in the PR body dismisses nothing. Generated marker spans (`<!-- files-changed:begin -->` through `<!-- files-changed:end -->`, and every other `<!-- name:begin -->` / `<!-- name:end -->` pair) are stripped before the section is read, so the generated block never declares anything, even when it sits under this heading. Write a reason on each bullet for the reviewer; the check reads only the path.

### Kept unplanned changes (runner-written)

Phase 5.5 writes this block when it keeps a change that the fidelity reviewer tagged `[unplanned-scope]` and that no post-plan fix commit introduced. It is delimited by `<!-- kept-unplanned:begin -->` and `<!-- kept-unplanned:end -->` and carries its own `## Kept unplanned changes` heading, one bullet per kept change: the behavior first, then the paths. Never move these bullets under `## Declared scope`. That section is the author's path list, and `bin/lib/plan-scope-conformance` treats every path in it as declared. Never hand-edit the block. To veto a kept change, revert it and let the next run drop the block.

An entry turns a `NOT READY` verdict into `READY` (or `READY WITH NOTES` when the review has notes) only when two things hold. The reviewer's finding quotes the owner as `owner: "..."`, and that quote appears in the verified `~/claude-plans/_intent/<branch>.md` payload. A hand-edited block alone changes nothing. To qualify a plan-driven run, go to the session where the owner asked for the extra change. Run `bin/capture-intent --list`, then `bin/capture-intent <indices>` on those turns, before you fire `bin/post-plan-now`. Without that file the verdict stays `NOT READY`. The sticky lists each qualifying item under `### Kept new scope (you asked for this)` with the owner's quoted words.

## Unplanned change reasons

When the runner lists unplanned paths in the pr-copy prompt, write a `## Unplanned change reasons` section with one bullet per path: a backticked path, a colon, and one line on why this branch changes it. The runner moves each reason onto that path's bullet in `## Unplanned changes` and removes the section. A path with no reason shows `(no reason given)`. The scope check reads only `## Declared scope`, so a reason here never clears a note. Never put these reasons under `## Declared scope`. That section silences the note for every path it names.

## Owner request

The harness writes an `## Owner request` section on plan-blind runs. It copies the turns from `~/claude-plans/_intent/<branch>.md`, the file `bin/capture-intent` writes in the ad-hoc session. The first line under the heading is `<!-- owner-request: harness-written -->`. Models never write or edit this section. The harness removes a stale marked section when the intent file is gone.

For check 4c, a section carrying the marker is evidence of what the owner asked for. It bounds scope. It is no evidence that the diff is correct, and it discharges no `[BLOCKING]` finding. A `## Owner request` section without the marker is an unsupported hand-written claim and gets the same treatment as any other.

## Plan gaps

A `## Plan gaps` section lists must-appear `## Critical Files` paths the diff does not touch. Write one bullet per path with the reason: cut from scope, deferred to a named follow-up, or already shipped before the branch was cut (cite the PR). A bullet answers the advisory `SCOPE-NOTE: gap` line for that path. The `MISSING-FILE:` item keeps its own resolution rule: the `MISSING-FILE:` branch in `tools/postplan-harness/harness/conformance_fix.py`. `bin/lib/plan-scope-conformance` documents the label.

```markdown
## Plan gaps

- `ibl5/docs/decisions/0074-example.md` (example) (already refreshed by #2036 before this branch was cut)
```
