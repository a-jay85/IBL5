---
name: burndown
description: Run an automatic backlog burn-down: rank new issues, pick 5 units (backfilling freed units with further selection rounds), route each item to a plan or an ad-hoc worktree, and start it.
last_verified: 2027-01-01
---

# /burndown

Run an automatic backlog burn-down. Picks up to 5 units of work from the
highest-priority delta issues, routes each item, and starts implementation. When an
item closes as already fixed or is skipped, its unit is freed and a further selection
round fills it. An xhigh item costs 2 units, so a run can end at 4 of 5 when no
candidate fits the last unit.

## Exit-code contract (from `bin/lib/burndown.sh`)

| Code | Meaning |
|------|---------|
| 0 | success |
| 1 | completed but at least one item's live state was unknown (reported as unknown and never guessed) |
| 2 | usage error (bad subcommand, flag, or argument) |
| 3 | fail-closed abort (missing report, gh/git/jq failure, HOME unset, missing or malformed ledger) |

## Steps

**Preflight (model).** This run belongs on Sonnet 5.6. A session on any other model,
Opus included, stops here and tells the user to start the run with
`bin/backlog burndown-launch`, which opens `claude --model claude-sonnet-5-6 "/burndown"`
in the current directory. Continue on another model only when the user says to run it
here anyway. A skill's frontmatter `model:` does not switch the session model, so the
launcher is the pin.

State between bash blocks persists through `${TMPDIR:-/tmp}/burndown-run/`. Create
that directory at the start and remove it at the end.

```bash
W="${TMPDIR:-/tmp}/burndown-run"
mkdir -p "$W"
```

**1. Sweep, then delta.** Sweep every ledger first, then fetch the delta from the last triage report:

```bash
W="${TMPDIR:-/tmp}/burndown-run"
bin/backlog burndown-sweep > "$W/sweep.txt"
```

Exit 0 and exit 1 both continue, and `$W/sweep.txt` goes into the step 6 report. Exit 1
means at least one item's live state was unknown; the sweep closed nothing for that item.
Exit 3 stops the run with stderr shown to the user.
A `HELD #N <path> (...)` line names a skipped ad-hoc item whose worktree still has unshipped
work (dirty or ahead of origin/master, no PR, ledger older than 24h). `HELD-UNKNOWN` means
the probe failed. The sweep never changes either; ship the worktree or remove it.
A `STALE-PLAN` line names a queued item that has a plan file but no queue entry and no PR.
When the issue is already closed, the sweep retires the row to skipped and prints `RETIRED`
in place of `STALE-PLAN`. A failed issue lookup keeps the `STALE-PLAN` line.
A queued item whose recorded PR was closed unmerged is also retired with a `RETIRED` line once
its issue is closed and it has no queue entry; otherwise the `CLOSED` line stays.
A grouped item is retired only when every issue in its group is closed.
An `OPEN-BY-ISSUE` line names a queued item whose issue an open PR closes from a branch
automouse did not record. A `PR-UNKNOWN` line means the open-PR lookup failed, and the
sweep exits 1. Neither line changes the ledger.

```bash
W="${TMPDIR:-/tmp}/burndown-run"
bin/backlog burndown-delta > "$W/delta.json"
```

Exit 3 means the delta fetch failed (missing report, `gh` failure, or `HOME` unset). Stop
and show the stderr output to the user. If the error names a missing report, tell them to
run a full backlog triage first, then re-run `/burndown`. Never guess ranks.

**2. Rank (judgment).** Read `$W/delta.json`. If `.issues` is empty, skip to step 3.

Otherwise read `.calibration` from `$W/delta.json` as calibration context. It holds the
first five item lines of each `## P<N>` section of the current triage report, and an
empty section shows as `[]`. Do not open the report itself. Then rank every delta issue
into a ranks file at `$W/ranks.md` using `## P<N>` headings and lines shaped like the
report's own (e.g. `- [#42](url) Title — reason`).

```bash
W="${TMPDIR:-/tmp}/burndown-run"
bin/backlog burndown-refresh "$W/ranks.md"
```

On exit 2, fix the named defect (usually an omitted issue) and retry once. A second
failure stops the run.

**3. Pairs (judgment).** Selection now groups issues by itself. Two issues whose
bodies cite 2 or more shared files, outside `bin/lib/plan-overlap-exclude.txt`, with
the same review hold, become one plan of up to 3 issues and print a `GROUP` row.
`--pair A,B` stays as a manual override for two issues that one fix resolves together
and that share no files. Scan the P1 and P2 lines of the refreshed report for two such
issues and pass each as `--pair A,B`. Sharing no files is never enough to pair two
issues. With no pairs, pass nothing.

**4. Select.** Run the selection:

```bash
W="${TMPDIR:-/tmp}/burndown-run"
bin/backlog burndown [--pair A,B]... > "$W/select.txt"; rc=$?
grep -E '^SKIP|^LEDGER:' "$W/select.txt"; echo "exit $rc"
```

Run this block as one Bash tool call with `timeout: 600000`. The select can take several minutes on a box with many worktrees, and the default 120-second limit moves the call to the background. Never pass `run_in_background` here. The headless hook denies it and the turn is lost.

The full output stays in `$W/select.txt`. Only `SKIP` rows and the `LEDGER:` line reach
the transcript. The redirect keeps `rc`, so exit 3 stops the run with stderr shown to
the user. A pipe into `tee` or `grep` would report that pipe's status and hide the 3.
Stderr is left unredirected, so `cleared blocked on #N` lines still show.

Selection takes P1 first, then P2 to P4 items that cite website code, then the rest by
rank. Website code means the `ibl5/` folders classes, modules, themes, migrations, includes, blocks, language, config, jslib and design, plus `.php` files in the `ibl5/` root. Tests, docs and `class-scan:` items do not count. The ledger keeps
each item's real rank. Rank by severity in step 2 as usual.

Parse only the final `LEDGER:` line. `LEDGER: none` on the first round means all
delta issues are in flight or over budget. Show the SKIP rows and stop. On a later
round it means the run is full or out of candidates. Go to step 6.

A plan file, a queue entry or a worktree's plan holds an issue in flight only when it commits to it. That means a ref right after a closing keyword (`closes`, `fixes`, `resolves` or `refs`, in any case or tense), or any ref inside the plan's `## Backlog issues` section. Fenced lines never count, unless the fence is still open at the end of the file. A bare mention, such as a deferral under `## Deferred Security Gaps` or `## Out of Scope`, leaves the issue free to pick. An open PR body still holds every issue it mentions.

A picked issue that shares 2+ real files with an unstarted queued plan prints `fold-into <slug>`. Its prompt re-plans both under a new slug that takes the queued plan's slot through `bin/automouse/queue swap`. A started plan (`.attempts`, `.failure` or `.lock`) keeps its entry and the new plan gets `depends_on`.

Under `bin/burndown-loop`, a first-round `LEDGER: none` also writes the batch's empty
sentinel (the path in `IBL5_BURNDOWN_EMPTY_SENTINEL`). The loop calls a batch empty only
when that file exists. A live-unknown round (exit 1) writes no sentinel. Run step 4
exactly as written; the sentinel needs no action from the skill.

A `SKIP ... skip-label: <label>` row is a tagged item. It consumes no unit. The skip
labels are `blocked`, `out-of-repo`, and `deferred`. A human adds `deferred` to an issue
that needs its own design pass before any run should pick it. A
`cleared blocked on #N` line on stderr means the blocking PR closed and the item is
eligible again.

**Repeat-skip park.** Selection prints `SKIP #N ... repeat-skip: ...` for an issue with free-text skips (`why=`, no skip label) in 2 or more batches, on one day or several. A `burndown-fire exit <code>` skip is a failed run, so it never counts and the issue comes back in the next batch. The park lasts 3 days from the latest counted skip; after that, selection offers the issue again. A pair is skipped when either member is parked. Selection computes the park from the ledgers on every run and writes nothing to GitHub. A human adds `deferred` to stop an item for good. To list the current parks, source `bin/lib/burndown.sh` and run `bd_repeat_skips`.

**5. Per picked item** (read items with `jq .items[]` from the ledger path), in ledger
order:

**Liveness (must run something).** Execute the check the issue implies: the cited
test, the grep over the cited `file:line`, or the failing command. Reading code alone
does not count. Keep the command and an output excerpt in `$W/liveness-<n>.txt`.

If already fixed: `bin/backlog close <n> "<command + excerpt>"`, then:

```bash
bin/backlog burndown-record <ledger> <n> status=closed-fixed
```

**Route.** First read the item's `.fold_into`, `.depends_on` and `.also_closes`. If any is non-empty,
the item cannot ship ad-hoc. `.fold_into` and `.depends_on` mean it shares files with a queued plan.
`.also_closes` means it is a group or a pair. The sweep closes every member once the PR merges,
and the ad-hoc helper reads only one issue body. Send the item to the plan route,
where `burndown-prompt` reads all three fields. The skip forms below still apply.

For every other item, apply `.claude/rules/work-triage.md` (cite it; do not restate its bar). An
item you cannot do gets one of four skip forms, then report why:

- Already tracked by a different issue `<m>`: close this one with a comment that points
  at the other issue, then record the skip. Write `<m>` as `#<m>` when it is in the
  backlog repo, or as `a-jay85/IBL5#<m>` when it is an IBL5 issue or PR.

  ```bash
  bin/backlog close <n> "Closing as a duplicate. Already tracked by <m>."
  bin/backlog burndown-record <ledger> <n> status=skipped why="tracked by <m>"
  ```

  The closed issue frees its unit, so backfill picks a replacement.
- Blocked on an open IBL5 PR: `bin/backlog burndown-record <ledger> <n> status=skipped reason=blocked blocked_by=<PR>`.
  This adds the `blocked` label and posts one comment with the PR number. The label
  clears itself on a later run once that PR merges or closes.
- The target files live outside the repo: `bin/backlog burndown-record <ledger> <n> status=skipped reason=out-of-repo`.
  The `out-of-repo` label stays until a human removes it.
- Any other reason: `bin/backlog burndown-record <ledger> <n> status=skipped why=<one line, at most 200 chars>`.
  A skip with no `why=` (and no `reason=`) exits 2 and writes nothing. The text lands in the item's `reason` field.

A `reason=` record that exits 3 means the ledger kept the skip but the tag failed.
Check `gh auth status`, then rerun `bin/backlog burndown-tag <n> reason=...`.

**Plan route.** Pick a kebab slug. Build the prompt with the script, then fire it:

```bash
W="${TMPDIR:-/tmp}/burndown-run"
f="$W/prompt-<n>.md"
bin/backlog burndown-prompt <ledger> <n> <slug> [--after <L1>]... \
    --evidence "$W/liveness-<n>.txt" > "$f" \
    && bin/backlog burndown-fire <ledger> <n> <slug> "$f"
```

Pass every earlier ledger of this run as `--after` so the `Do not touch` list covers the
whole batch. The script writes the task line, the branch slug, the Step 3 architect
directive from the item's `.tier`, pointers from `.paths`, the liveness evidence, and
the fixed constraints: verify the premise with a real scan or run, resolve migration
numbers at implement time, base on master, do not touch the paths of every other live
item across the given ledgers, emit `## Backlog issues` with
`closes a-jay85/IBL5-backlog#<n>` plus each `also_closes`, and carry a corpus diff for a
parser or gate change. Do not read `.claude/skills/plan-prompt/SKILL.md`. Exit 2 or 3
from `burndown-prompt` stops this item: record `status=skipped why=burndown-prompt exit <code>` and report the stderr.

An item with empty `.paths` claims no files and shares the batch like any other item.
Its `Do not touch` list carries the paths of every other live item. No other item's
list names it, so a collision with it surfaces as a merge conflict, fixed when the
later PR rebases. A group is one ledger item, so its members never appear in each
other's list.

`burndown-fire` runs `bin/plan-now` in its default queue mode and records the item. Never start automouse early.
Exit 0 means the plan is queued, and the script recorded `route=plan slug=<slug> status=queued`.
When `bin/plan-now` exits 4, its tier gate saw the selection tier and its own fresh hint disagree, with one side `xhigh`.
`burndown-fire` then rewrites the Step 3 directive to `plan-architect` and fires once more with `--tier-ok`.
So a hinted-up item and a hinted-down `xhigh` item both plan on Opus, because a Fable run needs the owner's OK.
Any other failure records `status=skipped why=burndown-fire exit <code>`, which frees the unit. Report the stderr.
Never pass `--tier-ok` yourself, and never fire an item a second time.
A run that prints `burndown-fire: plan-now accepted` and no `burndown-fire: recorded` line fired the plan and then failed the ledger write. Report it, and never record that item as skipped.
A run that prints neither line stopped before firing. Record `status=skipped why=burndown-fire exit <code>` for it.

**Ad-hoc route.** Never use it for an item with a non-empty `.fold_into`, `.depends_on` or `.also_closes`.
`bin/wt-new <slug>` (base master). Spawn one
`Agent(subagent_type: "sonnet-5-6")` per ad-hoc item with `model` omitted. Items with path refs hold
disjoint paths, so spawn them in one message. The helper prompt carries: the absolute
worktree path, the issue body, the liveness evidence, the paths it may touch, and these
rules. Edit only inside the worktree. Run the relevant tests. Leave the tree dirty. Do
not commit. Never run `bin/post-plan-now`. Reply in one line.

A pathless item (empty `.paths`) carries no path list, so the helper prompt says to keep
the change to the files the issue body names.

When a helper returns, read `git -C <wt> diff --stat` and re-run the helper's named
test in a subshell: `(cd <wt>/ibl5 && vendor/bin/phpunit <test>)` for a PHP test, or
`(cd <wt> && bash <test-script>)` for a `bin/` harness. A bare `cd <wt>` is denied in
a headless run, so keep the parentheses. Only when that passes:

```bash
(cd <wt> && bin/post-plan-now --auto)
bin/backlog burndown-record <ledger> <n> route=ad-hoc slug=<slug> status=shipped
```

The record omits `pr_url=` because the PR may not exist yet, and the next sweep records it.

A failed item:

```bash
bin/backlog burndown-record <ledger> <n> route=ad-hoc slug=<slug> status=skipped why=<what failed>
cd /Users/ajaynicolas/GitHub/IBL5-worktrees && /Users/ajaynicolas/GitHub/IBL5/bin/wt-remove /Users/ajaynicolas/GitHub/IBL5-worktrees/<slug> --if-empty
cd - >/dev/null
```

The `cd` goes to the worktrees parent because `--if-empty` keeps a worktree the shell sits in, and bash-guard Check 15 denies a persisting `cd` from a worktree into the main checkout. `cd -` then returns the shell, so the later relative `bin/` commands still resolve. The argument is the worktree directory, because `bin/wt-remove` looks a bare name up as a branch first and could remove a different worktree. `bin/wt-remove --if-empty` removes the worktree only when the helper left it empty (no commit, no tracked diff, no untracked file). An item whose helper edited anything prints a `kept` line, and its dirty worktree keeps the issue in flight through the Phase 3c worktree check. An item whose helper changed nothing loses its worktree and branch, so a later run can pick a fresh slug without leaving an empty one behind.
A failed ad-hoc item keeps its unit and its cost. Any other skip records cost 0, so the ledger's units_used counts only live units.

**Backfill.** Once every item in the current ledger has a settled status (closed-fixed,
skipped, queued, or shipped), check for freed units. If any item closed-fixed, or was
skipped with no ad-hoc route, run the selection again. Pass every ledger of this run so
far:

```bash
W="${TMPDIR:-/tmp}/burndown-run"
n=$(wc -l < "$W/select.txt")
bin/backlog burndown --after <L1> [--after <L2>]... [--pair A,B]... >> "$W/select.txt"; rc=$?
tail -n +"$((n + 1))" "$W/select.txt" | grep -E '^SKIP|^LEDGER:'; echo "exit $rc"
```

Run this block as one Bash tool call with `timeout: 600000`. Do not pass `run_in_background`. Step 4 gives the reason.

The `tail` prints only this round's rows, so the final `LEDGER:` line shown is this round's. Exit 3 stops the run as in step 4.

Process the new ledger with step 5 again. Repeat until the output ends in
`LEDGER: none`. The loop ends because every round either picks a new issue or returns
none. Issues from earlier ledgers are excluded and never come back.

**6. Report.** Show the full status. Run it for each ledger of the run:

```bash
bin/backlog burndown-status <ledger>
```

Show this verbatim, plus one line per closed-fixed or skipped item. Show `$W/sweep.txt`
above the status table. Tell the user to run `/burndown` again for the next batch.
Ad-hoc PRs carry no `Closes` line, so their issues close when the next run's sweep sees
the merge.

For unattended batches paced against the weekly usage window, a human runs
`bin/burndown-loop start` from a shell (`stop`, `status`, `run --dry-run` are the other
forms). A /burndown session never starts the loop itself.

`burndown-status` is read-only and safe to re-run anywhere. `burndown-sweep` (every
ledger, run by step 1) and `burndown-close-merged` (one ledger) are the only commands
that close issues after merge.

```bash
W="${TMPDIR:-/tmp}/burndown-run"
rm -rf "$W"
```
