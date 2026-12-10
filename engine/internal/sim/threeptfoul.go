package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// JSB 5.60 shooting fouls on 3-point attempts (J27, a-jay85/IBL5-backlog#1838).
// FUN_004d8570 in jsb560_decompiled.c: made-3 four-point roll 94054-94060
// (_DAT_00669e80), missed 3 roll 94102-94150 (local_110 at 94148,
// cleared at function entry 93309).
// Write-up: engine/docs/j27-foul-volume-2-port.md.

// threePtFoulCut is _DAT_00669e80: a 3-point attempt draws a shooting foul
// when the uniform draw is strictly below it.
const threePtFoulCut = 0.01

type threePtResult int

const (
	threePtMissed threePtResult = iota
	threePtMade
	threePtFouled // fouled missed 3: no FGA booked, 3 FTs shot
)

func threePtFoulFires(draw float64) bool { return draw < threePtFoulCut }

// threePtFoulRoll makes one 3-point shooting-foul roll and reports whether it
// fires. Its one draw comes from FUN_005c6100 and reads r.Raw(), so a replay
// logs api "raw" under the wrapper label the JSB draw log uses. The draw is
// scaled to [0, 1) as raw × 1/32768, so raw 327 fires and raw 328 does not.
func threePtFoulRoll(r *rng.RNG) bool {
	return threePtFoulFires(float64(r.Raw()) * (1.0 / (rng.RawMax + 1)))
}

// threePtShot resolves one 3-point attempt with JSB's 1% shooting-foul rolls.
// It rolls the make itself so a fouled miss books no FGA (JSB writes no
// attempt stat on the 94147-94148 branch). On an unfouled miss the event order
// stays attempt, miss, then block, as shotAttempt plus creditBlock emitted it.
func (gs *gameState) threePtShot(offense, defense *teamState, shooter, defender onCourt, sv float64, origin result.ShotOrigin, periodIdx int) threePtResult {
	shot := result.Event{
		Kind: result.EventShotAttempt, Period: gs.period, Clock: gs.clock,
		TeamID: offense.teamID, PlayerID: shooter.PID, ShotType: result.ShotThree, Origin: origin,
	}
	if gs.fieldGoalMade(shooter, sv, shotVarietySpan(shooter, result.ShotThree)) {
		gs.emit(shot)
		gs.creditMadeFieldGoal(offense, shooter, result.ShotThree, origin, periodIdx)
		if threePtFoulRoll(gs.rng) { // 94054-94060: four-point play
			gs.resolveFoulShot(offense, defense, shooter, defender, 1, true, false, false, periodIdx)
			observePathEnd(outcome3pt, pathEndAndOne)
		}
		return threePtMade
	}
	// A blocked three takes no block-text draws. The three-point caller pushes flag 1
	// (0x4d9c14) into FUN_004d7e10, which tests it at 0x4d7f08 and calls FUN_004efcd0
	// (string helpers only, no RNG draw); the caller then jumps to the foul roll at 0x4d9c9d.
	blocker, blocked := gs.blockRoll(defense.players, defender, true)
	block := result.Event{
		Kind: result.EventBlock, Period: gs.period, Clock: gs.clock,
		TeamID: offense.teamID, PlayerID: shooter.PID, DefenderID: blocker.PID,
	}
	// The missed-3 roll runs on every missed three, blocked or not (pl-0009
	// foul3_roll records draw on both block results). When it fires, the miss
	// becomes a fouled three on both paths. JSB has already credited the block
	// by then: FUN_004d7e10 books it at the call at 0x4d9c21, before the roll at
	// 0x4d9c9d, and nothing takes it back. Recording rec-20261210-2324, day 1,
	// game 2 holds one such trip, and its box score keeps the block.
	if threePtFoulRoll(gs.rng) { // 94102-94150: fouled missed 3
		if blocked {
			gs.emit(block)
		}
		gs.resolveFoulShot(offense, defense, shooter, defender, 3, false, true, false, periodIdx)
		return threePtFouled
	}
	gs.emit(shot)
	miss := shot
	miss.Kind = result.EventShotMiss
	gs.emit(miss)
	if blocked {
		gs.emit(block)
	}
	return threePtMissed
}
