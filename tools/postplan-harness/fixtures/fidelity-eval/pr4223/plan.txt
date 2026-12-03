---
impl_model: sonnet
---

> **Shared context:** `/Users/ajaynicolas/claude-plans/jsb-replay-day-start-pass-shared-context.md` — read first for measured findings and binding plan-time corrections.

# Wire the JSB per-game start pass into the jsbreplay replay and unblock pl-0027


## Phase 1: Record the BEFORE replay baseline for rec-20261123-0904 day 1

**No diff:** this phase only runs the existing replay against the base engine and saves its printed report to /tmp.

**Tier:** Haiku (inline — runs one provided command and saves its printed JSON line)

Shared context: `/Users/ajaynicolas/claude-plans/jsb-replay-day-start-pass-shared-context.md` holds every measured finding this plan relies on. This phase pins the BEFORE number from one run of the old code.

Run the replay for day 1 against the main checkout's engine (master cc94f5c68f, the branch base) and save the report:

```bash
cd /Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop && python3 -c "
import sys, json
from pathlib import Path
import diverge, loop
jsbn = Path('/Users/ajaynicolas/GitHub/IBL5/jsb-native')
rec = loop.load_index(jsbn)['recordings']['rec-20261123-0904']
got = diverge.run_day(Path(sys.argv[1]), jsbn, 'rec-20261123-0904', 1)
r = diverge.first_mismatch(game_entry_address=rec.get('game_entry_address'), **got)
print(json.dumps({k: r.get(k) for k in ('match','kind','game','index','global_index','jsb_fn','engine_caller','engine_fn','note','matched_draws','total_draws')}, sort_keys=True))
" /Users/ajaynicolas/GitHub/IBL5 | tee /tmp/jsb-replay-day-start-pass-before.json
```

Expected BEFORE (from the ledger's `week.first_mismatch`, confirmed by this run): `match false`, `game 0`, `global_index 0`, `jsb_fn FUN_005c6100`, `engine_caller sim.simGameWith`, `note caller-mismatch`, `matched_draws 0`, `total_draws 52393`. Paste the printed line into the PR body under "Replay before". If the run prints anything else (a different `global_index`, a `ReplayError`), stop and report: the plan's premise has moved.

Reuse: `diverge.run_day` and `diverge.first_mismatch` (the same pair `loop._replay_week` calls), `loop.load_index` for `game_entry_address`.

## Phase 2: Add the parity_loop blocked-row reopen rule and tests in jsb-native (lands on jsb-native main first)

**No diff:** this phase edits only the private jsb-native repo at its absolute path, so nothing in the IBL5 tree changes.

**Tier:** self

jsb-native is absent from worktrees. Edit and commit it at `/Users/ajaynicolas/GitHub/IBL5/jsb-native`. First run `git -C /Users/ajaynicolas/GitHub/IBL5/jsb-native status --porcelain` (must print nothing) and `git -C /Users/ajaynicolas/GitHub/IBL5/jsb-native pull --ff-only origin main`. The live loop refuses a dirty jsb-native tree (`jsb-native-dirty`), so finish the edits and commit in one sitting. A sibling plan may also edit `loop.py`; every anchor below is quoted text, so re-locate each by text after the pull.

### How the block point is recorded today (finding)

`data["week"]` is a single top-level ledger field. `_parity_step_inner` overwrites it on every parity step (`data["week"] = week`), so it holds the latest replay result and never the block-time point. No row field records where a row was blocked. The existing pl-0027 row therefore has no durable block point: its `global_index 0` lives only in the current `week.first_mismatch`, which the first parity step after the IBL5 merge overwrites. The design adds a durable row field and a one-time documented ledger commit for pl-0027.

### 2a. Record the block point when a pinned row blocks (future rows)

File: `/Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop/loop.py`, function `_dispatch_row`. Anchor on this unique text in the `status == "pinned"` branch:

```python
        if target["attempts"] == 2:
            target["status"] = "blocked"
            blockers.notify(ibl5, state, "reopen-failed-twice:" + rid,
```

Change it to write the block point before the notify, and to block a reopened row that regresses without firing a port. The full replacement of the pinned branch head:

```python
    if status == "pinned":
        reopened = target.get("reopened_past")
        if reopened is not None and _replay_point(rep) <= _replay_point(reopened):
            # Reopened after the replay passed this point, and the replay is back at or
            # before it: the cause is an engine regression, so block without a new port.
            target["status"] = "blocked"
            blockers.notify(ibl5, state, "reopen-regressed:" + rid,
                            "Row %s reopened after the replay passed day %s draw %s, yet the "
                            "replay diverges there again (day %s draw %s). Find the engine "
                            "change that regressed it, then reset the row by hand." % (
                                rid, reopened["day"], reopened.get("global_index"),
                                rep["day"], rep.get("global_index")), env)
            return {"status": "blocked", "id": "reopen-regressed:" + rid}
        target["attempts"] += 1
        if target["attempts"] == 2:
            target["status"] = "blocked"
            target["blocked_at"] = {"recording": data["week"]["recording"], "day": rep["day"],
                                    "global_index": rep.get("global_index")}
            blockers.notify(ibl5, state, "reopen-failed-twice:" + rid,
```

Keep the rest of the notify text, the `return {"status": "blocked", "id": "reopen-failed-twice:" + rid}`, and the `ledger.set_status(... "untraced" ...)` reopen line exactly as they are. The cap stays `== 2`. The regressed branch writes no `blocked_at`, so that row needs a hand reset and never auto-reopens again.

`flip_pass`'s `port-plan-failed-twice` block has no replay draw point. It writes no `blocked_at`, so those rows keep today's hand-reset behavior. Leave `flip_pass` untouched.

### 2b. The reopen rule, run before target dispatch

Add two module-level helpers directly above the line `def _dispatch_row(ibl5, jsbn, cfg, state, data, target, rep, env):`:

```python
def _replay_point(rep):
    """(day, global_index) of a replay position. A missing global_index (a box-score
    report, or a block point with no draw) sorts after every draw of that day."""
    gi = rep.get("global_index")
    return (rep["day"], float("inf") if gi is None else gi)


def _reopen_passed_blocks(data, week):
    """Reopen every blocked row whose recorded block point the replay now passes.

    A row qualifies when it carries blocked_at for the week's recording and the week's
    first mismatch sits strictly past that point (or the week matches outright). It
    returns to pinned with attempts 0, so no port fires; reopened_past keeps the point
    so a later regression to it blocks the row without a third port."""
    first = week.get("first_mismatch")
    reopened = []
    for row in data["rows"]:
        at = row.get("blocked_at")
        if row["status"] != "blocked" or not at or at.get("recording") != week.get("recording"):
            continue
        if first is not None and _replay_point(first) <= _replay_point(at):
            continue
        ledger.set_status(data, row["id"], "pinned", attempts=0, reopened_past=at,
                          note="unblocked: replay passed day%s draw %s" % (
                              at["day"], at.get("global_index")))
        row.pop("blocked_at", None)
        reopened.append(row["id"])
    return reopened
```

`ledger.set_status(data, row_id, status, **fields)` validates `status` against `STATUSES` and sets the extra fields; `pinned` is in `STATUSES`. If `set_status` rejects an unknown field key, set `attempts`, `reopened_past`, and `note` by direct assignment after a `set_status(data, row["id"], "pinned")` call instead; the tests below pin the resulting row either way.

Wire it in `_parity_step_inner`. Anchor on:

```python
    data["week"] = week
```

and insert on the next line:

```python
    _reopen_passed_blocks(data, week)
```

It runs before `rep = week["first_mismatch"]`, before the done check, and before `_dispatch_row`, over all rows. The first mismatch after the IBL5 merge resolves to a different address, so `_dispatch_row` never revisits pl-0027; this placement is the only one that sees it. The ledger change publishes through the existing `_parity_step` diff check (`_publish_ledger(jsbn, data, "parity: replay week")`). `replay_report` stays read-only because it never calls `_parity_step_inner`.

Before the IBL5 PR merges, the replay still fails at global_index 0, so the rule is a no-op. That makes landing jsb-native first safe.

### 2c. Unit tests

File: `/Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop/tests/test_loop.py`. Copy the ledger and row setup from `test_begin_mismatch_on_pinned_row_reopens_then_blocks`. Add these methods to its test class:

- `test_reopen_passed_block_reopens_row_to_pinned`: blocked row, `attempts 2`, `blocked_at {recording rec-A, day 1, global_index 0}`; week `{recording rec-A, first_mismatch {day 1, global_index 60}}`. Assert status `pinned`, `attempts 0`, no `blocked_at`, `reopened_past == {recording rec-A, day 1, global_index 0}`, return value `[row id]`.
- `test_reopen_passed_block_keeps_row_at_same_draw`: same row, first mismatch `{day 1, global_index 0}`. Assert the row is unchanged (deep-equal to a copy taken before the call) and the return value is `[]`.
- `test_reopen_passed_block_ignores_other_recording`: week recording `rec-B`, first mismatch `{day 2, global_index 5}`. Row unchanged.
- `test_reopen_passed_block_reopens_when_week_matches`: `first_mismatch None`. Row reopens to pinned.
- `test_reopen_passed_block_skips_row_without_block_point`: blocked row with no `blocked_at` (the `port-plan-failed-twice` shape). Row unchanged.
- `test_dispatch_records_block_point_on_second_failure`: pinned row at `attempts 1`, `data["week"]["recording"] = "rec-A"`, rep `{day 1, global_index 0}`. Call `loop._dispatch_row` with the fakes the existing reopen test uses. Assert the return id `reopen-failed-twice:<id>` and `blocked_at == {recording rec-A, day 1, global_index 0}`.
- `test_dispatch_blocks_regressed_reopened_row_without_port`: pinned row, `attempts 0`, `reopened_past {rec-A, 1, 0}`, rep `{day 1, global_index 0}`. Assert return id `reopen-regressed:<id>`, status `blocked`, `attempts` still 0, no `blocked_at`, plan_slug unchanged, and the fake for `_restore_then_row` never called.
- `test_dispatch_reopened_row_later_divergence_counts_attempt`: same row, rep `{day 1, global_index 500}`. Assert status `untraced` and `attempts 1` (today's re-trace path).
- `test_parity_step_reopens_blocked_row_before_dispatch`: drive `_parity_step_inner` with a fake `_replay_week` whose first mismatch is `{day 1, global_index 60}` and resolves to a different address than the blocked row. Assert the blocked row is `pinned` afterwards and the dispatch went to the other row.

Run: `cd /Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop && python3 -m unittest -k reopen -k dispatch_records -k parity_step_reopens tests.test_loop` and then the whole suite `python3 -m unittest discover -s tests`. Both must pass.

**Negative check** (state-machine rows): delete the `_reopen_passed_blocks(data, week)` call, run `test_parity_step_reopens_blocked_row_before_dispatch`, see it fail, restore. Change the regressed comparison `<=` to `<`, run `test_dispatch_blocks_regressed_reopened_row_without_port`, see it fail, restore.

### 2d. One-time documented ledger commit for pl-0027

A one-time ledger commit is still needed: pl-0027 blocked before `blocked_at` existed, and its only record of the block point is the current `week.first_mismatch`, which the next parity step overwrites. Write the field through the ledger's own writer, guarded by asserts so a moved premise aborts:

```bash
cd /Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop && python3 -c "
from pathlib import Path
import ledger
p = Path('/Users/ajaynicolas/GitHub/IBL5/jsb-native/parity/ledger.json')
d = ledger.load(p)
r = next(x for x in d['rows'] if x['id'] == 'pl-0027')
assert r['status'] == 'blocked' and r['attempts'] == 2 and 'blocked_at' not in r, r
w = d['week']; fm = w['first_mismatch']
assert w['recording'] == 'rec-20261123-0904' and fm['day'] == 1 and fm['global_index'] == 0, w
r['blocked_at'] = {'recording': 'rec-20261123-0904', 'day': 1, 'global_index': 0}
ledger.save(p, d)
"
```

Then commit and push both changes to jsb-native main, code first, ledger second:

```bash
git -C /Users/ajaynicolas/GitHub/IBL5/jsb-native add tools/parity_loop/loop.py tools/parity_loop/tests/test_loop.py
git -C /Users/ajaynicolas/GitHub/IBL5/jsb-native commit -m "parity_loop: reopen a blocked row once the replay passes its block point"
git -C /Users/ajaynicolas/GitHub/IBL5/jsb-native add parity/ledger.json
git -C /Users/ajaynicolas/GitHub/IBL5/jsb-native commit -m "ledger: record pl-0027 block point (rec-20261123-0904 day 1 draw 0) so the reopen rule can see it"
git -C /Users/ajaynicolas/GitHub/IBL5/jsb-native push origin main
```

The ledger commit message documents the one hand-run write. After the IBL5 PR merges and the main checkout pulls, the next parity step replays past draw 59, `_reopen_passed_blocks` returns pl-0027 to `pinned` with `attempts 0`, and dispatch goes to the new first-mismatch target. No hand step remains.

Reuse: `ledger.set_status`, `ledger.load`, `ledger.save`, `blockers.notify`, `_publish_ledger` through `_parity_step`.

## Phase 3: Switch dayStartScaledPass to Raw draws and label it FUN_005c6100

**Tier:** Sonnet (inline — three small edits in two files from a full recipe, checked by the existing DrawSites and pin tests)

Pre-impl characterization (run-only, before editing): `cd engine && go test -count=1 -run '^(TestTracePinnedPl0027|TestDrawSitesCoverEveryCallSite|TestDrawSitesAddressesMatchDocComments)' -v ./internal/sim/` passes on the old code. Use the exact pin-test function name declared in `engine/internal/sim/tracepinned_pl0027_test.go` if it differs from `TestTracePinnedPl0027`.

### 3a. `engine/internal/sim/daystartpass.go`

Replace the doc comment that opens `// dayStartScaledPass ports the once-per-sim-day league record pass. For each` and ends `// The engine has no sim-day loop, so no game code calls it.` with:

```go
// dayStartScaledPass ports JSB's start-of-game record pass, whose draws come
// from FUN_005c6100. For each record, in order, it copies the block out, takes
// one raw draw scaled by that record's scale, truncates the draw toward zero,
// and writes the block back unchanged. It returns the written-back blocks and
// the truncated draws. It draws through r.Raw() so a replay logs api "raw",
// the form the JSB draw log matches. GameStartPass calls it at the head of every
// game cmd/jsbreplay replays; the live game sim does not call it.
```

The comment holds exactly one `FUN_` token. Do not name the caller function's address here: a second token blanks the DrawSites label.

Change the draw line, anchored on `draws[i] = int(scaledDraw(r.Float64(), float64(scales[i])))`, to:

```go
		draws[i] = int(scaledDraw(float64(r.Raw())/float64(rng.RawMax+1), float64(scales[i])))
```

The replay RNG's `Float64()` is `raw/32768` (`engine/internal/rng/replay.go`), and `rng.RawMax+1` is 32768, so the pin test's truncated values stay identical.

Append the exported wrapper after `dayStartScaledPass` (package `cmd/jsbreplay` is `main` and cannot call the unexported function):

```go
// GameStartPassDraws is the number of draws the game-start pass takes: one per
// roster slot, 2 teams x 30 slots, matching the 60 leading draws of every
// recorded game.
const GameStartPassDraws = 2 * 30

// GameStartPass runs dayStartScaledPass once on r at the start of a replayed
// game. The recorded values fix every draw, so it passes zero blocks and a fixed
// scale of 1 and discards the written-back blocks and truncated draws; the true
// per-slot scales live in JSB memory and do not change any draw value.
// Only cmd/jsbreplay calls it.
func GameStartPass(r *rng.RNG) error {
	blocks := make([]dayStartBlock, GameStartPassDraws)
	scales := make([]int, GameStartPassDraws)
	for i := range scales {
		scales[i] = 1
	}
	_, _, err := dayStartScaledPass(blocks, scales, r)
	return err
}
```

`GameStartPass` calls no RNG method itself, so every draw's logged caller is `sim.dayStartScaledPass` (`callerName` in `engine/internal/rng/replay.go` takes the first frame outside `internal/rng`).

### 3b. `engine/internal/sim/drawsites.go`

Change `"sim.dayStartScaledPass": "",` to `"sim.dayStartScaledPass": "FUN_005c6100",`.

### 3c. New sim test

In `engine/internal/sim/daystartpass_test.go` add `TestGameStartPassTakesSixtyRawDraws`: build `rng.NewReplay` over 61 values (`i*541 % 32768` for i in 0..60), call `GameStartPass`, assert `len(rep.Draws()) == 60`, every draw has `API == "raw"` and `Caller == "sim.dayStartScaledPass"`, and each `Value` equals the matching input. Add `TestGameStartPassExhaustsOnShortList`: 59 values, `GameStartPass` panics with `*rng.ExhaustedError` (recover and type-assert), proving the pass needs exactly 60.

Post-impl: `cd engine && go test -count=1 -run '^(TestGameStartPass|TestTracePinned|TestDrawSites)' -v ./internal/sim/` passes.

**Negative check:** change `GameStartPassDraws = 2 * 30` to `2 * 29`, run `TestGameStartPassTakesSixtyRawDraws`, see it fail, restore. Revert the draw line to `r.Float64()`, see the `API == "raw"` assertion fail, restore.

Reuse: `scaledDraw`, `rng.NewReplay`, `rng.RawMax`, `(*rng.RNG).Raw`, `(*rng.RNG).Draws`.

## Phase 4: Call the start-of-game pass at the head of every replayed game, with a jsbreplay test

**Tier:** Sonnet (inline — one call site plus test edits from a full recipe, checked by the new jsbreplay tests)

### 4a. `engine/cmd/jsbreplay/main.go`

In `replayGame`, insert the pass after the `defer func() { ... }()` block, so an exhaustion inside the pass becomes an `Exhausted` game through the existing recover. Anchor on the unique line `	res, err := sim.SimulateWith(b1, 0, sim.Options{RNG: rep})` and insert directly above it:

```go
	// Every recorded game opens with JSB's start-of-game record pass (60 draws),
	// so the replay runs it on the same RNG before the game's own draws.
	if err = sim.GameStartPass(rep); err != nil {
		return gameOut{}, err
	}
```

The draw index `I` in `writeDrawLines` is the position in `rep.Draws()`, so the 60 pass draws take indexes 0..59 and the game's draws continue from 60 with no gap. `writeDrawLines` already labels `Fn: sim.DrawSites[d.Caller]`, which now yields `FUN_005c6100`. Leave `replayDay`, `writeDay`, and the live `simGameWith` path untouched.

Update the doc comment line `// replayGame plays one game from the recorded values on a one-game copy of the` block by appending: `// It runs sim.GameStartPass first, matching the 60 draws at the head of every recorded game.`

### 4b. `engine/cmd/jsbreplay/main_test.go`

New tests, copying the bundle and game setup from `TestReplayGameWritesDrawLog`:

- `TestReplayGameStartsWithGameStartPass`: values = 60 leading values (`i*541 % 32768`) followed by the value list `TestReplayGameWritesDrawLog` uses. Call `replayGame`, then `writeDrawLines` into a buffer. Decode the JSON lines. Assert lines 0..59 have `caller == "sim.dayStartScaledPass"`, `fn == "FUN_005c6100"`, `api == "raw"`, `i == index`, and `v` equal to the leading values; assert line 60 has `i == 60` and a caller other than `sim.dayStartScaledPass`.
- `TestReplayGameExhaustsInsideGameStartPass`: 59 values. Assert `out.Exhausted != nil`, `out.Exhausted.Caller == "sim.dayStartScaledPass"`, `len(out.Draws) == 59`, and `err == nil`.

Existing tests this change forces to edit: `TestReplayGameWritesDrawLog`, `TestReplayGameExhaustionIsExtraDraw`, and `TestWriteDayWritesAllOutputs` feed value lists that now start with the pass. Prepend 60 values to each fixture list and shift each asserted index by 60. Capture the new expected lines from one run of the edited code; never predict them. Keep each test's original property (draw-log shape, exhaustion as an extra draw, all outputs written).

Post-impl: `cd engine && go test -count=1 -run '^(TestReplayGame|TestWriteDay)' -v ./cmd/jsbreplay/` passes, then `cd engine && go test -count=1 ./...` passes.

**Negative check:** replace `if err = sim.GameStartPass(rep); err != nil {` with `if false {`, run `TestReplayGameStartsWithGameStartPass`, see it fail on line 0's caller, restore.

Reuse: `replayGame`, `writeDrawLines`, `drawLine`, the `TestReplayGameWritesDrawLog` fixture.

## Phase 5: Run the AFTER replay and confirm the first mismatch moved past global_index 59

**No diff:** this phase only runs the replay against the branch worktree's engine and records its printed report.

**Tier:** Haiku (inline — runs one provided command and asserts two numbers from its JSON)

Run the Phase 1 command with the worktree root as `ibl5`, so `diverge.run_day` runs `go run ./cmd/jsbreplay` from `/Users/ajaynicolas/GitHub/IBL5-worktrees/jsb-replay-day-start-pass/engine`:

```bash
cd /Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop && python3 -c "
import sys, json
from pathlib import Path
import diverge, loop
jsbn = Path('/Users/ajaynicolas/GitHub/IBL5/jsb-native')
rec = loop.load_index(jsbn)['recordings']['rec-20261123-0904']
got = diverge.run_day(Path(sys.argv[1]), jsbn, 'rec-20261123-0904', 1)
r = diverge.first_mismatch(game_entry_address=rec.get('game_entry_address'), **got)
out = {k: r.get(k) for k in ('match','kind','game','index','global_index','jsb_fn','engine_caller','engine_fn','note','matched_draws','total_draws')}
print(json.dumps(out, sort_keys=True))
assert r['match'] or (r['global_index'] > 59 and r['matched_draws'] >= 60), out
" /Users/ajaynicolas/GitHub/IBL5-worktrees/jsb-replay-day-start-pass
```

Required AFTER: `matched_draws >= 60` and `global_index > 59`. Paste the printed line into the PR body under "Replay after" and name the new target from its `jsb_fn`, `engine_caller`, and `global_index`. If the assert fails at `global_index` 0..59, the label or api is wrong: read the first mismatching line of the engine draw log and fix Phase 3 before continuing.

## Must preserve

- `engine/cmd/jsbreplay/main.go` recover guard in `replayGame`: the deferred `recover()` that turns `*rng.ExhaustedError` into `gameOut{Draws: rep.Draws(), Exhausted: ex}` and re-panics anything else. The pass call sits after it so exhaustion inside the pass still lands there.
- `engine/cmd/jsbreplay/main.go` early error return `if err != nil { return gameOut{}, err }` after `rng.NewReplay(values)`.
- `engine/internal/sim/daystartpass.go` length guard: `if len(blocks) != len(scales)` returning the `day-start pass: %d blocks but %d scales` error.
- `/Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop/loop.py` early return in `_dispatch_row`: `if status == "blocked": return {"status": "blocked", "id": "row-blocked:%s" % rid}`.
- `/Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop/loop.py` the 2-attempt cap `if target["attempts"] == 2:` in `_dispatch_row` and `if row["attempts"] == 2:` in `flip_pass`, both unchanged in value.
- `/Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop/loop.py` the `except diverge.ReplayError as exc: return _replay_blocker(...)` guard in `_parity_step_inner`; the reopen call goes after it, so a failed replay reopens nothing.
- `/Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop/loop.py` the `if data != before:` publish check in `_parity_step`, which is how the reopen reaches the committed ledger.

## Critical Files

- `engine/internal/sim/daystartpass.go` (Phase 3: Raw draw, single-token doc comment, `GameStartPass` and `GameStartPassDraws`)
- `engine/internal/sim/drawsites.go` (Phase 3: `sim.dayStartScaledPass` label set to `FUN_005c6100`)
- `engine/internal/sim/daystartpass_test.go` (Phase 3: two new `TestGameStartPass*` tests)
- `engine/cmd/jsbreplay/main.go` (Phase 4: `sim.GameStartPass(rep)` at the head of `replayGame`)
- `engine/cmd/jsbreplay/main_test.go` (Phase 4: two new tests, plus the forced fixture edits to `TestReplayGameWritesDrawLog`, `TestReplayGameExhaustionIsExtraDraw`, `TestWriteDayWritesAllOutputs`)
- `engine/internal/sim/tracepinned_pl0027_test.go` (unchanged; run-only, must stay green after the Raw switch)
- `engine/internal/sim/drawsites_test.go` (unchanged; run-only cover and doc-comment tests)
- `engine/internal/rng/replay.go` (reference; `Float64` is `raw/32768`, `callerName` picks the logged caller)

## Approach

The jsb-native edits in Phase 2 (`tools/parity_loop/loop.py`, `tools/parity_loop/tests/test_loop.py`, and one `parity/ledger.json` commit) land on jsb-native main at `/Users/ajaynicolas/GitHub/IBL5/jsb-native`, outside the IBL5 diff, so they are not Critical Files entries.

The replay gains JSB's start-of-game record pass by calling the already-pinned `dayStartScaledPass` through a new exported `sim.GameStartPass` at the head of every `replayGame`, on the game's own replay RNG. The pass draws through `r.Raw()` and its doc comment carries the one `FUN_005c6100` token, so each of the 60 leading draws logs `caller sim.dayStartScaledPass`, `fn FUN_005c6100`, `api raw`, which is what `diverge.first_mismatch` requires. I rejected a once-per-day call in `writeDay`: the measured recording opens every game with the 60 draws, so a per-day call fixes game 0 only and the replay fails again at game 1 draw 0. I also rejected deriving per-slot scales from the `.plr`: recorded values fix every draw, and the truncated results are unused.

On the jsb-native side, a blocked row now carries `blocked_at` (recording, day, global_index) when the 2-attempt cap trips, and `_reopen_passed_blocks` runs on each fresh replay result before target dispatch. A row whose block point the replay now passes returns to `pinned` with `attempts 0`, so no port fires. I rejected a rule inside `_dispatch_row`'s blocked branch: once the replay passes draw 59 the first mismatch resolves to a different address, so dispatch never visits pl-0027 again. I rejected reading the block point from `data["week"]` at reopen time, because every parity step overwrites `week`.

Hold analysis (gate 14). The IBL5 diff touches only Go replay tooling under `engine/cmd/jsbreplay` and a replay-only function in `engine/internal/sim`. It has no SQL, no endpoint, no UI, no migration, and the live `simGameWith` path is untouched (matrix row 12). Recommend `auto_merge: true`. The reopen rule lives in the private jsb-native repo and lands there first, outside the IBL5 merge gates. It keeps the 2-attempt cap at 2: it only clears a block when the replay's own result proves the blocked draw now matches, and a reopened row that regresses to its old point blocks at once with no new port (`reopen-regressed`). That makes it an additive evidence-driven reset, and no executable IBL5 gate accepts an input it rejected before.

## Design decisions

- **Self-resolved: per-game call site.** The pass runs in `replayGame`, once per game, on that game's `rep`. Measured: all 7 games of day 1 and all 5 of day 2 open with exactly 60 `FUN_005c6100` draws, and each game's recorded value list already includes them.
- **Self-resolved: exported wrapper.** `cmd/jsbreplay` is package `main` and cannot call the unexported `dayStartScaledPass`. `GameStartPass` makes no RNG call itself, so every draw's caller stays `sim.dayStartScaledPass` and no new DrawSites key appears.
- **Self-resolved: zero blocks and scale 1.** The 60 draws are 2 teams x 30 roster slots. Recorded values fix each draw and the block writes back unchanged, so the replay needs neither true scales nor block contents.
- **Self-resolved: block-point storage.** A new row field `blocked_at`, written at the `reopen-failed-twice` site. `week` is overwritten each step and cannot serve as the record.
- **Self-resolved: pl-0027 migration.** One documented ledger commit writes `blocked_at {rec-20261123-0904, 1, 0}`, guarded by asserts on the row and the current `week`. A code backfill from `week` would need caller resolution to tie the mismatch to the row, and it would run only once.
- **Self-resolved: cross-recording blocks.** `_reopen_passed_blocks` compares only within the recording named in `blocked_at`. A new recording re-indexes every draw, so a position from one recording says nothing about another.
- **Self-resolved: the cap after reopening.** A reopened row keeps `reopened_past`. If the replay later diverges at or before that point and resolves to the row, `_dispatch_row` blocks it with `reopen-regressed`, writes no `blocked_at`, and fires no port. A later, distinct divergence in the row's code takes today's path (`attempts 1`, re-trace).

## Verification Matrix

| # | What to verify | Test type | Timing | Test file / location |
|---|---------------|-----------|--------|---------------------|
| 1 | Characterization: the pl-0027 pin test and both DrawSites tests pass on the old code before Phase 3; dropping a draw from the `for i := range blocks` loop would fail the pin test's draw count | CLI-executable | pre-impl (characterization) | `cd engine && go test -count=1 -run '^(TestTracePinned\|TestDrawSites)' -v ./internal/sim/` |
| 2 | BEFORE: day 1 of rec-20261123-0904 on the base engine prints `global_index 0`, `matched_draws 0`, `note caller-mismatch`, `engine_caller sim.simGameWith`; the assert fails if the premise moved (one-time-check: plan-time baseline from one replay run) | CLI-executable | pre-impl (characterization) | `cd /Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop && python3 -c "import sys, json; from pathlib import Path; import diverge, loop; j=Path('/Users/ajaynicolas/GitHub/IBL5/jsb-native'); rec=loop.load_index(j)['recordings']['rec-20261123-0904']; r=diverge.first_mismatch(game_entry_address=rec.get('game_entry_address'), **diverge.run_day(Path(sys.argv[1]), j, 'rec-20261123-0904', 1)); print(json.dumps(r, sort_keys=True, default=str)); assert r['global_index'] == 0 and r['matched_draws'] == 0" /Users/ajaynicolas/GitHub/IBL5` |
| 3 | `GameStartPass` takes exactly 60 draws with the recorded values; changing `GameStartPassDraws = 2 * 30` to `2 * 29` fails `TestGameStartPassTakesSixtyRawDraws` | CLI-executable | post-impl | `cd engine && go test -count=1 -run '^TestGameStartPassTakesSixtyRawDraws$' -v ./internal/sim/` |
| 4 | Every pass draw logs `api raw` and caller `sim.dayStartScaledPass`; reverting the draw line to `r.Float64()` fails `TestGameStartPassTakesSixtyRawDraws` on the api assertion | CLI-executable | post-impl | `cd engine && go test -count=1 -run '^TestGameStartPassTakesSixtyRawDraws$' -v ./internal/sim/` |
| 5 | Negative path: a 59-value list exhausts inside the pass with `*rng.ExhaustedError`; changing `GameStartPassDraws` to `2 * 29` lets 59 values pass and fails `TestGameStartPassExhaustsOnShortList` | CLI-executable | post-impl | `cd engine && go test -count=1 -run '^TestGameStartPassExhaustsOnShortList$' -v ./internal/sim/` |
| 6 | The replay's draw log opens each game with 60 lines of caller `sim.dayStartScaledPass`, `api raw`, `i` 0..59, and the game's own draws continue at `i` 60; replacing `if err = sim.GameStartPass(rep); err != nil {` with `if false {` fails `TestReplayGameStartsWithGameStartPass` | CLI-executable | post-impl | `cd engine && go test -count=1 -run '^TestReplayGameStartsWithGameStartPass$' -v ./cmd/jsbreplay/` |
| 7 | Those 60 log lines carry `fn FUN_005c6100`; setting `"sim.dayStartScaledPass": "FUN_005c6100",` back to `""` fails `TestReplayGameStartsWithGameStartPass` on the fn assertion | CLI-executable | post-impl | `cd engine && go test -count=1 -run '^TestReplayGameStartsWithGameStartPass$' -v ./cmd/jsbreplay/` |
| 8 | Negative path: a 59-value game ends `Exhausted` with caller `sim.dayStartScaledPass` and no error; removing the pass call (`if false {`) makes the exhaustion caller a game-sim function and fails `TestReplayGameExhaustsInsideGameStartPass` | CLI-executable | post-impl | `cd engine && go test -count=1 -run '^TestReplayGameExhaustsInsideGameStartPass$' -v ./cmd/jsbreplay/` |
| 9 | DrawSites cover and doc-comment tests stay green with the new label; adding a second `FUN_` token to the `dayStartScaledPass` doc comment fails `TestDrawSitesAddressesMatchDocComments` | CLI-executable | post-impl | `cd engine && go test -count=1 -run '^(TestDrawSitesCoverEveryCallSite\|TestDrawSitesAddressesMatchDocComments)$' -v ./internal/sim/` |
| 10 | The pl-0027 pin test stays green after the Float64-to-Raw switch; changing the pass loop to `for i := range blocks[1:] {` drops a draw and fails it | CLI-executable | post-impl | `cd engine && go test -count=1 -run '^TestTracePinned' -v ./internal/sim/` |
| 11 | The forced fixture edits keep the existing jsbreplay tests green with 60 leading values; removing the pass call (`if false {`) shifts every index back by 60 and fails `TestWriteDayWritesAllOutputs` | CLI-executable | post-impl | `cd engine && go test -count=1 -run '^(TestReplayGame\|TestWriteDay)' -v ./cmd/jsbreplay/` |
| 12 | Live sim output unchanged: every existing engine golden and determinism test passes, and only jsbreplay calls `GameStartPass`; a call to it inside `simGameWith` would shift every live draw and fail the golden tests (mutation-prose: the live-path insertion is a multi-line edit in a file this plan does not touch) | CLI-executable | post-impl | `cd engine && go test -count=1 ./...` |
| 13 | Reopen rule: a blocked row with `blocked_at` day 1 draw 0 returns to `pinned`, `attempts 0`, with `reopened_past` set when the first mismatch sits at draw 60 or the week matches; a row at the same draw, in another recording, or with no `blocked_at` stays unchanged; changing the rule's `<=` to `<` reopens the same-draw row and fails `test_reopen_passed_block_keeps_row_at_same_draw` (mutation-prose: the code lives in the private jsb-native repo outside the IBL5 tree) | CLI-executable | post-impl | `cd /Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop && python3 -m unittest -v -k reopen_passed_block tests.test_loop` |
| 14 | The second failure at a pinned row writes `blocked_at {recording, day, global_index}`; deleting the `target["blocked_at"] = ...` assignment fails `test_dispatch_records_block_point_on_second_failure` (mutation-prose: the code lives in the private jsb-native repo outside the IBL5 tree) | CLI-executable | post-impl | `cd /Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop && python3 -m unittest -v -k dispatch_records_block_point tests.test_loop` |
| 15 | Negative path, no third dead port: a reopened row whose replay regresses to its old point blocks as `reopen-regressed` with `attempts` unchanged and no port fired, while a later divergence takes the re-trace path at `attempts 1`; changing the regressed check `<=` to `<` fails `test_dispatch_blocks_regressed_reopened_row_without_port` (mutation-prose: the code lives in the private jsb-native repo outside the IBL5 tree) | CLI-executable | post-impl | `cd /Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop && python3 -m unittest -v -k regressed_reopened_row -k reopened_row_later_divergence tests.test_loop` |
| 16 | The parity step reopens the blocked row before dispatch while dispatch goes to the new target; deleting the `_reopen_passed_blocks(data, week)` call fails `test_parity_step_reopens_blocked_row_before_dispatch` (mutation-prose: the code lives in the private jsb-native repo outside the IBL5 tree) | CLI-executable | post-impl | `cd /Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop && python3 -m unittest -v -k parity_step_reopens_blocked_row tests.test_loop` |
| 17 | The whole parity_loop suite stays green with the new rule, including the existing `test_begin_mismatch_on_pinned_row_reopens_then_blocks`; raising the cap `== 2` to `== 3` would fail that existing test (mutation-prose: the code lives in the private jsb-native repo outside the IBL5 tree) | CLI-executable | post-impl | `cd /Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop && python3 -m unittest discover -s tests` |
| 18 | The documented ledger commit gave pl-0027 the block point `{rec-20261123-0904, 1, 0}` (or the rule already moved it to `reopened_past`) (mutation-prose: the ledger lives in the private jsb-native repo outside the IBL5 tree) (one-time-check: reads the committed ledger once) | CLI-executable | post-impl | `python3 -c "import json; d=json.load(open('/Users/ajaynicolas/GitHub/IBL5/jsb-native/parity/ledger.json')); r=[x for x in d['rows'] if x['id']=='pl-0027'][0]; p={'recording':'rec-20261123-0904','day':1,'global_index':0}; print(r['status'], r.get('blocked_at'), r.get('reopened_past')); assert p in (r.get('blocked_at'), r.get('reopened_past'))"` |
| 19 | AFTER: day 1 on the branch engine matches at least 60 draws and the first mismatch sits past `global_index` 59 at a new named target; removing the pass call would put it back at draw 0 (mutation-prose: the run takes the full day-1 replay, longer than a mutation check allows) (one-time-check: plan-time replay of the private recording) | CLI-executable | post-impl | `cd /Users/ajaynicolas/GitHub/IBL5/jsb-native/tools/parity_loop && python3 -c "import sys, json; from pathlib import Path; import diverge, loop; j=Path('/Users/ajaynicolas/GitHub/IBL5/jsb-native'); rec=loop.load_index(j)['recordings']['rec-20261123-0904']; r=diverge.first_mismatch(game_entry_address=rec.get('game_entry_address'), **diverge.run_day(Path(sys.argv[1]), j, 'rec-20261123-0904', 1)); print(json.dumps(r, sort_keys=True, default=str)); assert r['match'] or (r['global_index'] > 59 and r['matched_draws'] >= 60)" /Users/ajaynicolas/GitHub/IBL5-worktrees/jsb-replay-day-start-pass` |

All verification is automated — no manual testing needed.

## Executable Mutations

```mutation
row: 3
file: engine/internal/sim/daystartpass.go
match: const GameStartPassDraws = 2 * 30
replace: const GameStartPassDraws = 2 * 29
check: cd engine && go test -count=1 -run '^TestGameStartPassTakesSixtyRawDraws$' ./internal/sim/
```

```mutation
row: 4
file: engine/internal/sim/daystartpass.go
match: draws[i] = int(scaledDraw(float64(r.Raw())/float64(rng.RawMax+1), float64(scales[i])))
replace: draws[i] = int(scaledDraw(r.Float64(), float64(scales[i])))
check: cd engine && go test -count=1 -run '^TestGameStartPassTakesSixtyRawDraws$' ./internal/sim/
```

```mutation
row: 5
file: engine/internal/sim/daystartpass.go
match: const GameStartPassDraws = 2 * 30
replace: const GameStartPassDraws = 2 * 29
check: cd engine && go test -count=1 -run '^TestGameStartPassExhaustsOnShortList$' ./internal/sim/
```

```mutation
row: 6
file: engine/cmd/jsbreplay/main.go
match: if err = sim.GameStartPass(rep); err != nil {
replace: if false {
check: cd engine && go test -count=1 -run '^TestReplayGameStartsWithGameStartPass$' ./cmd/jsbreplay/
```

```mutation
row: 7
file: engine/internal/sim/drawsites.go
match: "sim.dayStartScaledPass":                   "FUN_005c6100",
replace: "sim.dayStartScaledPass":                   "",
check: cd engine && go test -count=1 -run '^TestReplayGameStartsWithGameStartPass$' ./cmd/jsbreplay/
```

```mutation
row: 8
file: engine/cmd/jsbreplay/main.go
match: if err = sim.GameStartPass(rep); err != nil {
replace: if false {
check: cd engine && go test -count=1 -run '^TestReplayGameExhaustsInsideGameStartPass$' ./cmd/jsbreplay/
```

```mutation
row: 9
file: engine/internal/sim/daystartpass.go
match: // from FUN_005c6100. For each record, in order, it copies the block out, takes
replace: // from FUN_005c6100 and FUN_004e4e90. For each record, in order, it copies the block out, takes
check: cd engine && go test -count=1 -run '^TestDrawSitesAddressesMatchDocComments$' ./internal/sim/
```

```mutation
row: 10
file: engine/internal/sim/daystartpass.go
match: for i := range blocks {
replace: for i := range blocks[1:] {
check: cd engine && go test -count=1 -run '^TestTracePinned' ./internal/sim/
```

```mutation
row: 11
file: engine/cmd/jsbreplay/main.go
match: if err = sim.GameStartPass(rep); err != nil {
replace: if false {
check: cd engine && go test -count=1 -run '^TestWriteDayWritesAllOutputs$' ./cmd/jsbreplay/
```

Rows 12 through 19 carry `(mutation-prose: ...)` in their cells: rows 13 to 18 test code or data in the private jsb-native repo outside the IBL5 tree, row 12 needs a multi-line insertion in an untouched file, and row 19 is a full day-1 replay.

## Out of Scope

- Making the live game sim (`simGameWith`) take the 60 start-of-game draws. This PR leaves live output unchanged; whether the live sim needs them is a separate decision to record as a follow-up.
- Deriving the true per-slot scales or block contents from the `.plr` (reverse-engineering work the replay does not need).
- Raising or otherwise changing the 2-attempt cap, and widening auto-merge.
- The sibling replay-progress plan and its gate.
- pl-0011's thin capture.
- Auto-reopening rows blocked by `flip_pass` (`port-plan-failed-twice`): they carry no replay draw point and keep today's hand reset.
- Reopening a row across recordings: a new recording re-indexes every draw, so `blocked_at` applies only to its own recording.
- Any edit under `/Users/ajaynicolas/GitHub/IBL5/jsb-native/cleanroom/` or to the ibl-engine repo.

