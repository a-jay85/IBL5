package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// The live JSB 5.60 code-4 turnover path (live trace
// ~/claude-plans/_reports/2026-11-16-jsb-tov-trace.md). A code-4 pick is always a
// turnover. One draw decides whether it is an offensive foul. The rest go
// through the steal split ported from FUN_004e2fc0 (00_MASTER_REFERENCE.md
// "Steal Probability"), which splits turnovers into steals and plain turnovers
// and never generates one.

// offensiveFoulOnTurnover is the share of code-4 turnovers that become offensive fouls.
const offensiveFoulOnTurnover = 0.1 // const 0.1 at 0x4da7a0, live trace 2026-11-16

// stealCapLeagueSTL48 is the league STL/48 the steal cap reads at runtime, at
// full precision. The live trace of the steal roll rounded it to 2.043 (row
// league STL/48, see engine/docs/j27-live-outcome-map-port.md Residuals); the
// pl-0014 capture carries the exact double, and the cap operand on every
// record equals it × 5 bit for bit. The foul-bucket baseline reads it too
// (foulBucketWeight). leagueSTL48 (1.834) only scales stlRate's rating fallback
// and caps defQuality.
//
// JSB loads the rate from the season's .plr, so it moves from league to league.
// This constant is the pl-0014 capture league's value; a live sim reads
// bucket3League.stealRate, which falls back to it.
const stealCapLeagueSTL48 = 2.043037974683544

// stealCapParam is the steal routine's cap operand: league STL/48 × 5. The
// steal pool's ceiling is stealCap(stealCapParam). JSB multiplies two doubles,
// so the product rounds once in float64. A Go constant expression is exact and
// lands one bit away, so stealCapParam is a variable built from float64 values.
var stealCapParam = stealCapProduct(defQualityCapTeamMult, stealCapLeagueSTL48)

// stealCapProduct returns mult × league rounded once in float64.
func stealCapProduct(mult, league float64) float64 { return mult * league }

// stealCap is the steal pool's ceiling for cap operand param: param × 1.5.
func stealCap(param float64) float64 { return param * defQualityCapMultiplier }

// stealRollInput is one player's input to the steal roll: a rate and the live
// energy. For a defender the rate is stealRollSTL; for an offensive player it
// is stealRollTOV.
type stealRollInput struct {
	rate   float64
	energy int
}

// stealRollSTL is the steal rate the steal roll reads for a defender: JSB's
// +0xDD0, the Confidence-projected STL/MIN×44 the bundle carries as DD0. The
// projection scales STL by a factor f built from Confidence and conditioning
// and truncates it before it divides, so the rate differs from stlRate's raw
// STL/MIN×44 whenever f is not 1. A player with no real-life minutes takes
// stlRate's rating stand-in.
func stealRollSTL(p onCourt) float64 {
	if p.RealLifeMIN > 0 {
		return p.DD0
	}
	return stlRate(p)
}

// stealRollTOV is the turnover rate the steal roll reads for an offensive
// player: JSB's +0xDD8, the Confidence-projected TOV/MIN×48 the bundle carries
// as DD8, before the usage shrink. A player with no real-life minutes takes
// tovRate's rating stand-in.
func stealRollTOV(p onCourt) float64 {
	if p.RealLifeMIN > 0 {
		return p.DD8
	}
	return tovRate(p)
}

// rollInputs lists a team's on-court players in slot order with rate(p) and
// their live energy.
func rollInputs(t *teamState, rate func(onCourt) float64) []stealRollInput {
	in := make([]stealRollInput, len(t.players))
	for i, p := range t.players {
		in[i] = stealRollInput{rate: rate(p), energy: p.energy}
	}
	return in
}

// turnoverFatigue is the fatigue the turnover pool weights by: (energy × 1/30 +
// 100) × 0.01, with no cap and no floor. A fresh player (energy above zero)
// scores above 1.0, so (2.0 − turnoverFatigue) shrinks below 1.0, and past
// 3000 energy it turns negative. JSB multiplies by the reciprocal of 30, and
// the capture matches that bit for bit. The shared fatigueFactor caps at 1.0
// and floors energy at 0, so the turnover pool cannot use it.
func turnoverFatigue(energy int) float64 {
	// Each float64 conversion rounds a product, so Go never fuses it into a
	// multiply-add (here or in an inlined caller) and the turnover pool matches
	// JSB bit for bit.
	return float64((float64(float64(energy)*(1.0/30.0)) + 100.0) * 0.01)
}

// stealFatigue is the fatigue the steal pool weights by: turnoverFatigue capped
// at 1.0, with no floor. Negative energy gives a fatigue below 1.0 and shrinks
// the defender's bin, which the shared fatigueFactor (it floors energy at 0)
// would miss; the pl-0014 capture pins this on its negative-energy records.
func stealFatigue(energy int) float64 {
	if f := turnoverFatigue(energy); f < 1.0 {
		return f
	}
	return 1.0
}

// stealTerms lists each defender's steal-pool bin width, rate × stealFatigue,
// in slot order, and their sum.
func stealTerms(def []stealRollInput) ([]float64, float64) {
	terms := make([]float64, len(def))
	var total float64
	for i, d := range def {
		terms[i] = float64(d.rate * stealFatigue(d.energy))
		total += terms[i]
	}
	return terms, total
}

// turnoverEdges lists the offense's running turnover pool in slot order: edge
// i is Σ over slots 0..i of (2.0 − turnoverFatigue) × rate. The last edge is
// the steal roll's range.
func turnoverEdges(off []stealRollInput) []float64 {
	edges := make([]float64, len(off))
	var total float64
	for i, p := range off {
		total += float64((foulBaseFatigueRef - turnoverFatigue(p.energy)) * p.rate)
		edges[i] = total
	}
	return edges
}

// turnoverRange is the offense's turnover pool, the steal roll's range: the
// last turnoverEdges edge, or 0 for an empty offense.
func turnoverRange(off []stealRollInput) float64 {
	edges := turnoverEdges(off)
	if len(edges) == 0 {
		return 0
	}
	return edges[len(edges)-1]
}

// stealEdges lists the defenders' running steal pool in slot order, the bin
// edges the stealer scan reads. When total passes ceiling, every running sum
// is scaled by ceiling/total, so the edges split the capped pool.
func stealEdges(terms []float64, total, ceiling float64) []float64 {
	scale := 1.0
	if total > ceiling {
		scale = ceiling / total
	}
	edges := make([]float64, len(terms))
	var raw float64
	for i, t := range terms {
		raw += t
		edges[i] = raw * scale
	}
	return edges
}

// stealBin scans every one of the defenders' half-open bins (prev, edge] from
// stealEdges for roll, with prev 0 for the first bin. The scan does not stop at
// a match, so when a negative term makes the edges fall and two bins hold the
// roll, the later bin wins. A zero-width bin never matches. No match returns
// index 0 (the first defender) with false: JSB starts its result at slot 1 and
// only a match moves it, so a negative roll, which comes from a negative
// turnover pool, credits the first defender. No terms returns -1.
func stealBin(terms []float64, total, ceiling, roll float64) (int, bool) {
	if len(terms) == 0 {
		return -1, false
	}
	hit, ok := 0, false
	var prev float64
	for i, cum := range stealEdges(terms, total, ceiling) {
		if roll > prev && roll <= cum {
			hit, ok = i, true
		}
		prev = cum
	}
	return hit, ok
}

// stealSlot runs the steal roll on one raw draw and returns 0 for no steal or
// the stealer's 1-based slot in def. The roll is raw × 1/32768 × the offense's
// turnover pool. It is a steal when the roll falls below the defense's steal
// pool: the last stealEdges edge, which is the steal total, or the total
// rescaled to stealCap(param) when it passes the cap. The stealer is the
// defender whose bin holds the same roll (stealBin), and a roll no bin holds
// credits the first defender. The turnover pool goes negative once an
// offensive player's energy passes 3000, so the roll can fall below every bin.
func stealSlot(def, off []stealRollInput, param float64, raw int) int {
	if len(def) == 0 {
		return 0
	}
	roll := float64(raw) * (1.0 / (rng.RawMax + 1)) * turnoverRange(off)
	terms, total := stealTerms(def)
	ceiling := stealCap(param)
	edges := stealEdges(terms, total, ceiling)
	if roll >= edges[len(edges)-1] {
		return 0
	}
	i, _ := stealBin(terms, total, ceiling, roll)
	return i + 1
}

// stealTermSum is the defense's uncapped steal total: Σ over defenders of
// stealRollSTL × fatigue.
func stealTermSum(defense *teamState) float64 {
	_, total := stealTerms(rollInputs(defense, stealRollSTL))
	return total
}

// stealPool is the defense's steal pool: stealTermSum capped at
// stealCap(stealCapParam).
func stealPool(defense *teamState) float64 {
	total := stealTermSum(defense)
	if ceiling := stealCap(stealCapParam); total > ceiling {
		return ceiling
	}
	return total
}

// turnoverPool is the offense's turnover pool, the steal roll's range
// (turnoverRange over the on-court offense).
func turnoverPool(offense *teamState) float64 {
	return turnoverRange(rollInputs(offense, stealRollTOV))
}

// resolveTurnoverPath runs the code-4 turnover path for ball handler bh and
// reports whether it ended in a steal (which arms the defense's fast break).
// Draw order: the offensive-foul draw, then the steal roll right after it, with
// no draw between them. An offensive foul skips the steal roll and takes two
// substitution sweeps (runSubSweep). A plain turnover takes one sweep after
// the steal roll. On a steal the stealer pick reuses the steal roll and draws
// nothing, and then stealTextDraws makes JSB's three play-by-play draws; a
// steal runs no sweep. An offensive foul charges bh a turnover and a personal foul
// tagged FoulSiteOffensiveTurnover (feeding foul-out like any other foul) and
// shoots no free throws. It leaves the offense's team fouls alone: JSB counts
// those only on a defensive foul. JSB picks the
// stealer from the same steal roll, and so does this port (stealSlot).
// Both draws come from FUN_005c6100 and read r.Raw(), so a replay logs api
// "raw", the form the JSB draw log matches. Each scales the raw value the way
// that routine does: raw × 1/32768 × scale, with scale 1 for the offensive-foul
// draw and the offense's turnover pool for the steal roll. JSB makes no injury
// draw on this path, so the path does not call maybeInjure.
func (gs *gameState) resolveTurnoverPath(offense, defense *teamState, bh onCourt, code outcomeCode) bool {
	gs.emit(result.Event{
		Kind: result.EventTurnover, Period: gs.period, Clock: gs.clock,
		TeamID: offense.teamID, PlayerID: bh.PID,
	})
	if float64(gs.rng.Raw())*(1.0/(rng.RawMax+1)) < offensiveFoulOnTurnover {
		gs.chargeFoul(offense, bh, result.FoulSiteOffensiveTurnover)
		// JSB runs the substitution sweep twice on an offensive foul: once
		// after the foul is charged and again after its play-by-play lines.
		// Nothing between them draws.
		gs.runSubSweep(gs.period, gs.clock)
		gs.runSubSweep(gs.period, gs.clock)
		observePathEnd(code, pathEndOffensiveFoul)
		return false
	}
	capParam := stealCapProduct(defQualityCapTeamMult, gs.bucket3League.stealRate())
	slot := stealSlot(rollInputs(defense, stealRollSTL), rollInputs(offense, stealRollTOV), capParam, gs.rng.Raw())
	if slot == 0 {
		gs.runSubSweep(gs.period, gs.clock) // a plain turnover runs one sweep right after the steal roll
		observePathEnd(code, pathEndTurnover)
		return false
	}
	stealer := defense.players[slot-1]
	stealTextDraws(gs.rng)
	gs.emit(result.Event{
		Kind: result.EventSteal, Period: gs.period, Clock: gs.clock,
		TeamID: offense.teamID, PlayerID: bh.PID, DefenderID: stealer.PID,
	})
	observePathEnd(code, pathEndSteal)
	return true
}

// stealTextDraws ports the RNG use of the routine JSB runs right after a steal
// to write the steal's play-by-play lines (parity row pl-0030). It makes three
// raw draws, each scaled to [0, 1) as raw × 1/32768, and stores them in order.
// The first picks the steal sentence, the other two pick the follow-up line.
// The routine changes no game state beyond those three values, and this engine
// writes no play-by-play text, so the port only consumes the draws and returns
// them to keep the stream in step with JSB.
// Its three draws come from FUN_005c6100 and read r.Raw(), so a replay logs api
// "raw" under the wrapper label the JSB draw log uses.
func stealTextDraws(r *rng.RNG) [3]float64 {
	var u [3]float64
	for i := range u {
		u[i] = float64(r.Raw()) * (1.0 / (rng.RawMax + 1))
	}
	return u
}

// pickStealerFromRoll credits the steal from a steal roll the way stealSlot
// does: the defender whose bin holds roll wins (stealBin, with the bins scaled
// to the capped pool). No bin matching returns the first defender with false;
// an empty defense returns the zero onCourt with false. It draws no RNG.
func pickStealerFromRoll(defense *teamState, roll float64) (onCourt, bool) {
	terms, total := stealTerms(rollInputs(defense, stealRollSTL))
	i, ok := stealBin(terms, total, stealCap(stealCapParam), roll)
	if i < 0 {
		return onCourt{}, false
	}
	return defense.players[i], ok
}
