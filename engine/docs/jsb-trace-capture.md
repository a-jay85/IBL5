---
description: Runbook for capturing per-call (input, output) pairs from the original JSB binary into a jsb-trace/1 JSONL file.
last_verified: 2026-12-03
---

# JSB per-call trace capture

A trace-pinned test needs the inputs and outputs of one JSB routine, call by call. This runbook produces that file.

## Why a new format

The existing traces count events per team-game. See `engine/docs/j27-foul-volume-port.md` and the other `engine/docs/j27-*-port.md` files. They give no (input, output) pair for a single engine function. A port cannot be pinned against a count. It can be pinned against a pair.

## Steps

1. Pick the routine. Note its entry address and its build.
2. Attach a Frida hook, or an x32dbg breakpoint pair. For x32dbg, follow `engine/docs/x32dbg-foul-divisor-pin-runbook.md`.
3. At the entry, dump the argument registers and the struct fields the routine reads. This is `in`.
4. At the return, dump the return value and the fields the routine wrote. This is `out`.
5. Write one JSONL record per call: `{"in": {...}, "out": {...}}`. Both values are JSON objects.
6. Prepend the header line with `format`, `source`, `jsb_build`, `function`, and `address`. The format is in `engine/testdata/jsb-captures/README.md`.
7. Save the file as `engine/testdata/jsb-captures/<name>.jsonl`.

## Landing a capture

A capture lands in its own PR, before the port PR that uses it. On a `jsb-capture-*` branch the JSB parity lane arms that PR on green CI when every changed file is a flat `engine/testdata/jsb-captures/*.jsonl` file (ADR-0292). Any other path keeps the owner hold.

The jsb-native parity loop writes its capture into an IBL5 worktree named `jsb-capture-<row>`, under `engine/testdata/jsb-captures/`. That worktree ships as a parity-lane capture PR (ADR-0292). `port` refuses until the file is on IBL5 `origin/master` with the same sha256. A PR that adds a capture and its evidence together holds as `capture-in-diff`. ADR-0286 (`ibl5/docs/decisions/0286-in-repo-jsb-trace-captures.md`) records this path.

## Using a capture

Write a test named `TestTracePinned...`. Load the file with `jsbtrace.MustLoad`. A missing capture fails the test. Feed each `in` to the ported function. Assert the result equals that record's `out`. The expected values live only in the capture.

## Trace-pinned evidence

A port PR that changes the golden snapshot can clear the owner hold with a `TestTracePinned*` test that loads a capture already on the base branch. The holds in this section and in § Replay progress for port branches apply only off the JSB parity lane. An in-lane `jsb-port-*` PR arms without the trace-pinned check (see § JSB parity lane below). Record the evidence with one `--ported` list per `--test`:

    cd tools/postplan-harness && python3 -m harness.trace_pinned record --branch <branch> \
        --test ./internal/sim:TestTracePinnedX --capture x.jsonl \
        --ported engine/internal/sim/x.go,engine/internal/result/result.go

The capture must sit under `engine/testdata/jsb-captures/` on the base branch, with the recorded sha256 and a size of at most 8 MiB. A capture over the cap holds as `capture-too-large`. An entry that names another capture host holds as `capture-bad-host`.

List every non-test engine `.go` file the PR changes for that routine. The check holds the PR when a changed non-test engine `.go` file is in no list, or when the pinned test executes no added line of a listed file. A comment-only edit, a pure deletion, a rename, and any file under `engine/cmd/` therefore hold for the owner. The reason strings live in `tools/postplan-harness/harness/trace_pinned.py`.

The check also runs a golden replay: TestGolden on a copy of the PR's engine tree, where the only package `sim` test file is the base branch's `golden_test.go`. The PR's golden files must pass it, so an edit to a test file cannot move the golden output on its own. A failed replay holds with a `golden-replay-*` reason. Keep `golden_test.go` buildable without any other test file, which `TestGoldenDriverSelfContained` checks. This replay is separate from the replay progress check below.

### Replay progress for port branches

A `jsb-port-<row>-rN` branch needs one more check before its trace-pinned evidence lifts the hold. At arming, `tools/postplan-harness/harness/replay_progress.py` replays the recorded week on the PR head and on its base. The base replay runs days 1 to 7 and stops at its first mismatching day. The head replay runs days 1 to that day. The hold lifts only when the head matches through that day, or when its first mismatch comes strictly later than the base's. Positions are ordered by day, then game, then draw, then matched draws, and a box-score-only mismatch ranks after every draw mismatch on its day. An equal or earlier position keeps the hold with `replay-no-progress:<row>:<position>`. The check keeps the hold with `replay-unavailable:<why>` when jsb-native or its current recording is missing, the recording changes during the check, `go run ./cmd/jsbreplay` fails, or the 40-minute budget runs out. Each replay writes only to its own temp copy of `parity/state`, so it never touches the loop's replay directory. Results are cached under `~/.cache/ibl5-postplan/replay-progress/`, keyed by the engine tree hash, the recording id and the baseline hash. Reason strings carry the row id and positions only.

## Whole-day replay

The whole-day recorder in jsb-native captures every `rand()` draw of a sim day together with the calling function, game enter and exit markers, and a league snapshot before each day. The recordings stay in jsb-native, pinned by commit and sha256 (ADR-0279). IBL5 holds none of them.

Run the replay tool by hand from `engine/`:

    go run ./cmd/jsbreplay -plr <ibl5.plr> [-sch <ibl5.sch>] -sco-pre <before.sco> \
        -sco-post <after.sco> -replay <replay.json> -out <dir>

`-sch` defaults to the `.sch` beside `-plr`. The day's games are the records `-sco-post` appends to `-sco-pre`. `-replay` holds `{"format":"jsb-replay/1","games":[[v,...],...]}`, one list of raw values per game in play order. The tool writes `engine_draws.jsonl` (one line per draw with its `caller` and the `fn` from `sim.DrawSites`, plus a final `exhausted` line when the engine wanted more draws than JSB made), `jsb_box.json` and `engine_box.json`. `-count-games` with `-sco-pre` and `-sco-post` prints `{"games":N}`. Exit codes are 0 for success, 2 for usage and 3 for an input error.

The divergence finder compares the two draw logs game by game and names the first index where they differ. It reports one of four kinds. `value-use` means the engine used the draw through `Float64` or `IntN`, so that call site is not ported yet and the next function is the JSB function at that index. `missing-draw` means the engine made fewer draws, so the next function is the JSB function that drew at that index. `extra-draw` means the engine drew where JSB did not, so the next function is the engine caller's JSB function, or the previous JSB function when the caller is unmapped. `box-score` means every draw matched and a box score field differs, so the finder names the game, player and field and no function.

A port reads `Raw()` and copies JSB's arithmetic on the raw value. It never wraps that value in `Float64` or `IntN`, because the replay source logs those as `value-use`.

`sim.DrawSites` takes its address for a function from that function's own doc comment, and only when the comment holds exactly one `FUN_` token. A function that cites two tokens, or none, maps to an empty string. `TestDrawSitesCoverEveryCallSite` fails until the table lists every function that draws.

The jsb-native loop reads this tool only through the flags above, and it waits or stops in three cases:

- `begin` idles with `ibl5-replay-unmerged` while the IBL5 checkout has no `engine/cmd/jsbreplay`.
- The recorder raises `game-boundary-unknown` when no candidate game probe enters as many times per day as `-count-games` reports. It never falls back to the first probe.
- `run_day` in `diverge.py` replays one recorded day through this tool and raises when the tool exits nonzero.

On the recorder side, `record_hook.js` flushes every second, well inside the 16 s idle window that ends a Sim Day in `simdays.py`. `tracehost.py` keeps only payloads that carry an `in`, `d` or `mark` key and drops the rest.

## JSB parity lane

The JSB parity lane (ADR-0292, `tools/postplan-harness/harness/parity_lane.py`) lets a parity PR arm on green CI with no owner step. Arming checks every changed path against the allowlist for the branch kind:

- A `jsb-port-*` branch may change `.go` files directly in `engine/internal/sim/` other than `golden_test.go`, the two sim golden files, its own `engine/trace-evidence/<branch>.json`, and this runbook.
- A `jsb-capture-*` branch may change only flat `engine/testdata/jsb-captures/*.jsonl` files. Each file must exist, hold more than 0 bytes, and stay at or under the 8 MiB capture cap.

One path outside the list keeps the owner hold on condition (7). Red CI and the plan-fidelity verdict still hold a lane PR.

When a replay result blocks a row, the parity loop parks that row and starts the next untraced row. The owner hears once, through the `all-parked` blocker, when no untraced row is left and no port is in flight. A new recording of a parked row lets the loop retry it.

## Rows blocked on a richer capture

A capture can be too thin to pin a port. Some records hold only the call's raw `args` and its `rand` draws in `in`, and only `ret` in `out`. Those records carry none of the record values the routine reads or writes. No Go port can be checked against such a capture, so the row stays at `captured` and gets no trace-pinned evidence.

Row pl-0029 is pinned only in part. `defMatchupQuality` in `engine/internal/sim/teamquality.go` ports the routine. `TestTracePinnedPl0029DefMatchupQuality` in `engine/internal/sim/tracepinned_pl0029_test.go` checks four things on every record: the cap base matches exactly, the routine takes one raw draw, the pre-cap total equals `dd0_sum`, and the record falls on the capped or uncapped path. The routine returns a double on the FPU stack, and the hook logged only the integer return register as `ret`. That register holds two values in the whole capture, one per path, so it carries no returned value. A recapture that logs the FPU-stack return as `out.value`, as pl-0025 does, would pin the returned double. Two further things stay open until then. The first running-sum slot adds the stack double just below the five zeroed slots, and only the returned value can show whether that double is 0. `dd0_sum` comes from the hook, so it cannot settle that point. The live outcome step calls the port through `liveDefMatchupQuality` ahead of the and-one and foul weights, and the foul coupling reads its value. Its cap reads `stealCapLeagueSTL48`, the same league STL/48 the steal cap reads. `TestTracePinnedPl0029LiveDraw` pins that the live call takes exactly one raw draw from `sim.randInt`. The half-court and transition paths no longer roll a defender before the outcome roll, because the day-1 draw stream of recording rec-20261129-1843 holds no draw there. The slot-matched defender stands in until the foul-time defender pick is ported. Games 0, 2 and 3 of that day now match through draw 69 and first differ at draw 70, the outcome roll's label.

Row pl-0031 is pinned in full. `blockLineupSum` in `engine/internal/sim/blocksum.go` ports the defending lineup's block sum. `TestTracePinnedPl0031BlockLineupSum` in `engine/internal/sim/tracepinned_pl0031_test.go` checks every record with exact equality: the one raw draw, all five running-sum slots after the cap, the pre-cap total, and the cap flag. No record in the capture passes the cap, so a synthetic test covers the rescale. The routine shares its running-sum core with the pl-0029 port. The 2pt and 3pt paths call it through `liveBlockLineupSum` after the outcome roll and right before the make roll, on half-court and fast-break attempts alike. `TestTracePinnedPl0031LiveDraw` pins that the live call takes exactly one raw draw from `sim.randInt`. With that draw in place, games 0, 2 and 3 of day 1 in recording rec-20261129-1843 match one draw further, through draw 89, 73 and 73. They first differ at the make roll, where JSB draws through `FUN_0047f5a0` and the engine calls `IntN(1000)`. Game 1 still stops at draw 62. In recording rec-20261203-0613, game 0 of day 1 then differed at draw 74, the and-one roll after a made fast-break 2. The values matched, but the engine drew it straight from `runTransitionPossession`, which has no `DrawSites` label. Both 2pt paths now roll it through `andOneMadeTwoRoll`, a raw draw labeled `FUN_005c6100`. `TestTracePinnedPl0031AndOneDrawSite` pins the block-sum draw and the and-one draw on both paths for every capture record. Game 0 now first differs at draw 75.

Row pl-0033 is pinned in full. `madeShotTextDraw` in `engine/internal/sim/scoringtext.go` ports the RNG use of the routine that writes each shot's play-by-play line. The routine draws once, a raw draw labeled `FUN_005c6100`, only when both its made flag and its and-one flag are set. It changes no game state beyond that draw. The hook logs each one-byte flag as a whole argument slot, and one caller leaves a pointer in the made slot, so the test reads only the low byte. `TestTracePinnedPl0033MadeShotTextDraw` in `engine/internal/sim/tracepinned_pl0033_test.go` checks every record with exact equality: the draw count (9 of 477 records draw), each draw's value and label, and the scaled value. The routine returns its text through a buffer the caller passes, so `out.ret` holds the buffer's address and always equals the buffer argument. The test checks that equality as a capture-shape check, and the port has no value to compare it with. Both 2pt paths call the port right after a made-2 and-one roll fires and before the foul draw. `TestTracePinnedPl0033LiveDraw` pins that order on the half-court and fast-break paths, and pins that a missed and-one roll takes no text draw.

The pl-0027 recapture added the record block that the routine copies out and writes back, and `TestTracePinnedPl0027DayStartPass` in `engine/internal/sim/tracepinned_pl0027_test.go` now pins the Go port in `engine/internal/sim/daystartpass.go`. The Go engine still has no sim-day loop, so no game code calls that port.

Row pl-0009 has two ported parts. `TestTracePinnedPl0009Pick` in `engine/internal/sim/tracepinned_pl0009_test.go` pins the shot-type pick in `engine/internal/sim/shotselect.go` against every pick record. The opening of FUN_004d8570 (coin 0x4d861a, slot 0x4d8688, roll 0x4d86a4) is ported as `transitionOpening` in `engine/internal/sim/transition.go`. `TestTracePinnedPl0009Opening` in `engine/internal/sim/tracepinned_pl0009_opening_test.go` pins it on `pl-0005-06fe31c.jsonl`, the older pl-0005 capture, because only that copy carries each call's `caller` field. The capture holds no player ratings, so it pins draw order and bounds only. The whole-day replay of recording rec-20261123-0904 now first stops on day 1, game 0, at draw 67. Both sides consume the same value there. The finder stops because JSB records a draw labelled `FUN_005c6100` and the `DrawSites` value of `sim.selectDefender` is empty. That label is the next parity step. One gap stays open in the opening. The engine treats the coaching adjust (+0x12c) as 0. The handler JSB holds between possessions needs no engine state in a headless run. At the top of every normal call, FUN_004d8570 overwrites that handler (+0x4c1c) from lineup entry +0x63a8 (lines 92937-92939). Only UI code sets +0x63a8, so every pick gets prior handler 0. All 1915 picker records in the two pl-0010 captures agree, and `TestPl0010CapturesHoldNoPriorHandler` in `engine/internal/sim/pl0010_prior_handler_test.go` pins it. Period 1 opens with flag +0x4be4 armed and every later period opens clear, because the period-advance block clears it at line 94400. `periodOpeningOutcome` in `engine/internal/sim/gameloop.go` models that. The later-period half rests on a static read, since no capture record carries a period. In recording rec-20261203-0613, game 0 of day 1 then differed at draw 76, the shooting-foul draw. The values matched, but `resolveFoulAt` read it through `Float64`, which has no `DrawSites` label. It now draws through `shootingFoulDraw` in `engine/internal/sim/teamfoul.go`, a raw draw labeled `FUN_005c6100` and scaled by 1/32768. `TestTracePinnedPl0009FoulDrawSite` pins that draw on every flag combination.

Row pl-0034 is pinned in part. `selectDefender` in `engine/internal/sim/rebound.go` ports the pick of the defender charged with a foul. `resolveFoulAt` in `engine/internal/sim/teamfoul.go` calls it on every foul, right after the shooting-foul draw. Each of the five slots gets a weight from its foul rate times (2 minus its fatigue), and the rate drops to two thirds when the player is in foul trouble. A raw draw scaled by the total picks a band, and the last matching band wins. A second draw through `randInt(5)` is taken every time and stands as the pick when no band matches. `TestTracePinnedPl0034Draws` in `engine/internal/sim/tracepinned_pl0034_test.go` checks every record: the two draws, their labels, and the weight total. `TestTracePinnedPl0034Pick` checks the returned slot on the 119 of 182 records where the capture totals fix every running weight. The capture logs only the total weight, so the other 63 records cannot pin the pick. A recapture that logs each defender's foul rate, or the five running weights, would pin them. The engine rate is a stand-in, (PF minus TOV/10) per 48 minutes from the real-life stats. The rates the totals imply sit a few fouls below that, so the per-player term is still open. The foul-trouble flag reuses `foulThreshold`, and the capture does not check that rule. In recording rec-20261203-0613, game 0 of day 1 now matches through draw 78 and first differs at draw 79. Draws 77 and 78 are this pick, and both match on value and label. JSB takes draw 79 and the next four raw draws in the substitution sweep, FUN_004db520 (row pl-0035), which runs after the foul and before the free throws. The engine's `checkSubstitutions` takes no draws, so the engine takes the free-throw `randInt(1000)` at draw 79 instead. The `sim.randInt` label is right; the fix is the sweep's lineup choice in row pl-0035.

Row pl-0035 is pinned in part. The routine is the in-game substitution sweep. `blowoutFlag` in `engine/internal/sim/blowout.go` ports the step that sets the game's blowout flag. The flag turns on in periods 1 to 3 when the margin is above 48 points. In period 4 it turns on when the margin is above 14 plus two per full minute left. Overtime never turns it on, and the sweep never clears it. `TestTracePinnedPl0035BlowoutFlag` in `engine/internal/sim/tracepinned_pl0035_test.go` checks the exit flag on all 310 records of the current capture with exact equality. No record in this capture turns the flag on, so `TestBlowoutFlagBranches` covers every branch that sets it. The test also checks the draw floors with both teams on auto-sub. Every record takes at least 50 draws, five per lineup slot. In the mid-game window every record takes at least 60, because each slot takes a sixth draw. That window is game time from 240 seconds to 2579 seconds, minus 1200 to 1680. Outside it, records take 50 to 56 draws. No game code calls the port yet, and `checkSubstitutions` still draws nothing. The engine runs that sweep before every possession, while JSB runs it after fouls, so a fixed number of draws added there would go out of step on the first possession. In recording rec-20261203-0613 the first mismatch is still draw 79. JSB takes it in this sweep and the engine takes the free-throw `randInt(1000)`. The `sim.randInt` label is right, so relabeling it would hide the gap and break `TestDrawSitesAddressesMatchDocComments`. The lineup choice stays open because the capture still lacks most of its inputs. The capture now logs the foul count of each player on court. Its candidate lists (the preliminary starter, the backup, and the three sorted picks) and the wider `ladder` list are 0 in every slot of all 310 records, so the hook still reads the wrong place for them. It also lacks each candidate's energy, foul count and injury counter, the two per-slot thresholds that the sixth draw is compared against, and the two per-slot mode flags. A recapture that logs those fields and a working candidate list would pin the lineup choice and the exact draw count.
