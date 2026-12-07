package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// JSB 5.60 shooting fouls on 3-point attempts (J27, a-jay85/IBL5-backlog#1838).
// FUN_004d8570 in jsb560_decompiled.c: made-3 four-point roll 94054-94060
// (_DAT_00669e80), missed unblocked 3 roll 94102-94150 (local_110 at 94148,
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
	// The same block check as a missed two (missBlockCheck, pl-0008): a blocked
	// three also takes the three block-text draws.
	var blocker onCourt
	blocked := gs.missBlockCheck(func() bool {
		var ok bool
		blocker, ok = gs.blockRoll(defense.players, defender, true)
		return ok
	})
	// backlog#1841, undetermined statically (engine/docs/j27-foul-volume-3-port.md):
	// at 94106 cVar6 = FUN_004d7e10() is 1 only when the FUN_004e3400 block roll
	// picks a blocker, and the 1% roll at 94131-94149 sits after the
	// if (cVar6 == '\0') block (94108-94127) on both paths. No block-stat write is
	// visible in the decompile, so the plan keeps the !blocked guard until a
	// debugger read (engine/docs/x32dbg-foul-divisor-pin-runbook.md) settles it.
	if !blocked && threePtFoulRoll(gs.rng) { // 94102-94150: fouled missed 3
		gs.resolveFoulShot(offense, defense, shooter, defender, 3, false, true, false, periodIdx)
		return threePtFouled
	}
	gs.emit(shot)
	miss := shot
	miss.Kind = result.EventShotMiss
	gs.emit(miss)
	if blocked {
		gs.emit(result.Event{
			Kind: result.EventBlock, Period: gs.period, Clock: gs.clock,
			TeamID: offense.teamID, PlayerID: shooter.PID, DefenderID: blocker.PID,
		})
	}
	return threePtMissed
}
