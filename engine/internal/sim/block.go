package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

const (
	// blockFraction is the pre-modifier ceiling for P(block): a fully-rated blocker
	// against a cold shooter starts here, before the front-contest reduction and
	// the per-made-FG penalty bring it down (so the attainable peak is slightly
	// under this value). It also reads as the rough share of 2pt/3pt misses that
	// are blocked. Documented validation-phase stand-in.
	blockFraction = 0.06

	// blockRatingScale maps a BLK rating to the [0, blockFraction] base: a rating
	// at or above this value contests at the ceiling. Documented stand-in (the
	// real per-game block-rate double does not exist before validation).
	blockRatingScale = 30.0

	// blockDirectionMod is the front-contest factor: base − base×0.04
	// (00_MASTER_REFERENCE.md L1396). The behind-contest ×0.04 easy path is
	// unmodeled in PR3b — there is no shot-direction data yet, so every contest is
	// treated as the harder front contest. Documented.
	blockDirectionMod = 0.04

	// blockMadeFGPenalty is the per-made-FG reduction: shooters who have already
	// made shots this game are harder to block (L1397), floored so P(block) ≥ 0.
	blockMadeFGPenalty = 0.001
)

// blockProbability returns P(this defender blocks this missed shot), in
// [0, blockFraction]. base = blockFraction × min(1, BLK/scale) × fatigue, reduced
// by the front-contest factor and by blockMadeFGPenalty per field goal the
// shooter has already made (shooterMadeFG = Game2GM + Game3GM so far), then
// floored at 0 so it can never go negative.
func blockProbability(defender onCourt, shooterMadeFG int) float64 {
	ratio := float64(defender.BLK) / blockRatingScale
	if ratio > 1 {
		ratio = 1
	}
	if ratio < 0 {
		ratio = 0
	}
	base := blockFraction * ratio * defender.fatigue
	base -= base * blockDirectionMod // front contest (harder)
	base -= blockMadeFGPenalty * float64(shooterMadeFG)
	if base < 0 {
		base = 0
	}
	return base
}

// blockRollDraw is the block step's uniform roll. Its one draw comes from
// FUN_005c6100 and reads r.Raw(), so a replay logs api "raw" under the wrapper
// label the JSB draw log uses. The draw is scaled to [0, 1) as raw × 1/32768.
func blockRollDraw(r *rng.RNG) float64 {
	return float64(r.Raw()) * (1.0 / (rng.RawMax + 1))
}

// blockRoll reports whether defender blocks shooter's missed field goal. JSB's
// block step takes two draws on every miss, blocked or not: a rand_int(5)
// default blocker slot, then the uniform roll against the defense's block
// weights. The weighted blocker pick is not ported, so the slot draw is taken
// and dropped, the passed defender stays the blocker, and the uniform roll is
// compared with the stand-in blockProbability.
func (gs *gameState) blockRoll(shooter, defender onCourt) bool {
	_ = randInt(gs.rng, 5)
	return blockRollDraw(gs.rng) < blockProbability(defender, gs.madeFG[shooter.PID])
}

// missBlockCheck ports FUN_004d7e10, the block check JSB runs on every missed
// field goal, two-point and three-point alike (parity row pl-0008). roll is the
// block step (FUN_004e3400): it takes that step's two draws and reports whether
// a blocker was picked. On a block the check then writes the block's
// play-by-play lines, which costs blockTextDraws' three draws. It reports
// whether the shot was blocked. JSB picks a second line routine when a caller
// flag is set. Every pl-0008 record has that flag clear, so only the
// blockTextDraws branch is ported.
func (gs *gameState) missBlockCheck(roll func() bool) bool {
	if !roll() {
		return false
	}
	blockTextDraws(gs.rng)
	return true
}

// creditBlock rolls for a block on a missed two-point field goal. On a block it
// emits EventBlock (TeamID = offense, PlayerID = shooter, DefenderID = blocker)
// — from which aggregateBoxes credits GameBLK to the contesting DEFENDER. The
// block penalty reads the live per-shooter made-FG tally (gs.madeFG), not a box
// row, so it stays correct after box stats became event-derived. It never
// changes make/miss and never touches the rebound path — the miss still flows
// to the rebound phase unchanged. The 3pt path calls missBlockCheck itself,
// because it orders the block event after its own miss events.
func (gs *gameState) creditBlock(offense, defense *teamState, shooter, defender onCourt) {
	if gs.missBlockCheck(func() bool { return gs.blockRoll(shooter, defender) }) {
		gs.emit(result.Event{
			Kind: result.EventBlock, Period: gs.period, Clock: gs.clock,
			TeamID: offense.teamID, PlayerID: shooter.PID, DefenderID: defender.PID,
		})
	}
}

// blockTextDraws ports the RNG use of the routine JSB runs right after a block
// of a missed two-point shot, to write the block's play-by-play lines (parity
// row pl-0038). It makes three raw draws, each scaled to [0, 1) as
// raw × 1/32768, and stores them in order. The routine changes no game state
// beyond those three values, and this engine writes no play-by-play text, so
// the port only consumes the draws and returns them to keep the stream in step
// with JSB.
// Its three draws come from FUN_005c6100 and read r.Raw(), so a replay logs api
// "raw" under the wrapper label the JSB draw log uses.
func blockTextDraws(r *rng.RNG) [3]float64 {
	var u [3]float64
	for i := range u {
		u[i] = float64(r.Raw()) * (1.0 / (rng.RawMax + 1))
	}
	return u
}
