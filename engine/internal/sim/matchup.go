package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// matchupQuality reimplements the deterministic 4-phase Matchup Quality
// Calculator (FUN_004e3860). Its output feeds the play-outcome selector as the
// "net advantage" that drives the and-one bucket weight.
//
// lineup is the ball handler's OWN team on the floor (the ball handler
// included), not the defense: capture pl-0016 holds the ball handler at his own
// slot of the row this routine walks in every record. The matched slot is the
// pass target, so the matched term is the pass target's assists per 48 against
// the league rate for that slot.
//
// phase4 is the Phase 4 accumulator (CEngine+0x33F0) that usageDominanceAdjust
// returns. The half-court site feeds it from gameState.usageAdjustFor; the
// transition site still passes 0.
func matchupQuality(bh onCourt, passSlot int, lineup []onCourt, leagueAST48ByPos [6]float64, phase4 float64) float64 {
	_, _, result := matchupQualityParts(bh, passSlot, lineup, leagueAST48ByPos, phase4)
	return result
}

// usageDominanceAdjust ports FUN_004e45a0, the routine that runs just before
// the matchup quality calculator. It builds the Phase 4 accumulator
// (CEngine+0x33F0) and shifts the three play-type ints oo, do and po.
//
// bhSlot is the ball handler's slot, 1..10: slots 1..5 are one team and slots
// 6..10 the other. flags is the per-slot usage-dominance flag array, indexed by
// slot 1..10. Its only values are 0 and ballHandlerFlagValue: no writer sets
// 1, 2 or 3, so the routine's branches for those values never run and its
// seventh argument has no effect. They are not ported. terms[0][pos] is the
// NonMatchedTerm (+0x350) of the away team's player at position pos (1..5),
// and terms[1][pos] the same for the home team. The two tables run in opposite
// orders: the home team holds flag slots 1..5 but the second half of terms. So
// the routine reads the ball handler's own team in both.
//
//   - When the ball handler's own flag is set, oo, do and po each drop by 2
//     and the accumulator stays 0.
//   - Otherwise, for each position on the ball handler's team whose flag is
//     set, the teammate at that position adds his term when it is above 0.
//   - Then each other flagged slot on the ball handler's team adds 1 to oo, do
//     and po.
//
// Capture pl-0021 pins all four outputs bit for bit.
func usageDominanceAdjust(bhSlot int, flags [ballHandlerFlagCount]int, terms [2][6]float64, oo, do, po int) (acc float64, ooOut, doOut, poOut int) {
	first, own := slotPG, 1
	if bhSlot > slotC {
		first, own = slotC+1, 0
	}
	if flags[bhSlot] == ballHandlerFlagValue {
		oo -= 2
		do -= 2
		po -= 2
	} else {
		for pos := slotPG; pos <= slotC; pos++ {
			v := terms[own][pos]
			if flags[first+pos-1] == ballHandlerFlagValue && v > 0 {
				acc = v + acc
			}
		}
	}
	for s := first; s <= first+4; s++ {
		if flags[s] == ballHandlerFlagValue && s != bhSlot {
			oo++
			do++
			po++
		}
	}
	return acc, oo, do, po
}

// usageAdjustFor runs usageDominanceAdjust for the ball handler bh of offense
// against defense, with the flag table the ball-handler pick left in
// gs.usageFlags. The home team holds slots 1..5 of that table and the away team
// slots 6..10, as usageDominanceFlagsFor writes them. It returns the Phase 4
// accumulator and a copy of bh whose OO, DriveOff and PO carry the shifted
// ratings. The play-type pick reads the ratings before this shift; the net
// advantage reads them after it.
func (gs *gameState) usageAdjustFor(bh onCourt, offense, defense *teamState) (phase4 float64, shifted onCourt) {
	var terms [2][6]float64
	for _, t := range [2]*teamState{offense, defense} {
		side := 0
		if t.isHome {
			side = 1
		}
		for _, p := range t.players {
			if p.slot >= slotPG && p.slot <= slotC {
				terms[side][p.slot] = p.NonMatchedTerm
			}
		}
	}
	slot := bh.slot
	if !offense.isHome {
		slot += 5
	}
	shifted = bh
	phase4, shifted.OO, shifted.DriveOff, shifted.PO = usageDominanceAdjust(slot, gs.usageFlags, terms, bh.OO, bh.DriveOff, bh.PO)
	return phase4, shifted
}

// matchupQualityParts is the routine's arithmetic. It returns the Phase 3 sum
// (acc), the Phase 1 rating term (normalized), and the result
// (acc + phase4 − normalized) × 0.2.
//
//   - Phase 1: the ball handler's matchup rating (+0x210) × 0.2 − 9.9. A bundle
//     without that rating falls back to FGP, then to JSB's default of 50.
//   - Phase 2: fatigue = (energy × 1/30 + 100) × 0.01, capped at 1.0. Energy below
//     0 is not clamped, unlike fatigueFactor.
//   - Phase 3: walk lineup in order. Skip the ball handler himself (by PID). The
//     pass-target slot adds (AST48 − leagueAST48[slot]) × 0.8 × fatigue. Every
//     other slot adds NonMatchedTerm × fatigue × weight, where weight is 0 when
//     the ball handler is in the PG slot and 1 otherwise. A pass target of 0
//     (no pass) counts as slot 1.
//
// Each product is rounded on its own so no platform fuses it with the add that
// follows; capture pl-0016 pins the unfused result bit for bit.
func matchupQualityParts(bh onCourt, passSlot int, lineup []onCourt, leagueAST48ByPos [6]float64, phase4 float64) (acc, normalized, result float64) {
	composite := bh.MatchupRating
	if composite <= 0 {
		composite = bh.FGP
	}
	if composite <= 0 {
		composite = 50
	}
	normalized = float64(float64(composite)*0.2) - 9.9

	fatigue := (float64(float64(bh.energy)*dat66d3a8) + dat669f40) * dat669e80
	if fatigue > 1.0 {
		fatigue = 1.0
	}

	weight := 1.0
	if bh.slot == slotPG {
		weight = 0.0
	}
	const matchedWeight = 0.8
	if passSlot < slotPG {
		passSlot = slotPG
	}
	for _, d := range lineup {
		if d.PID == bh.PID {
			continue
		}
		if d.slot != passSlot {
			acc += float64(d.NonMatchedTerm * fatigue * weight)
		} else {
			acc += float64((d.DefAST48 - leagueAST48ByPos[d.slot]) * matchedWeight * fatigue)
		}
	}
	return acc, normalized, (acc + phase4 - normalized) * 0.2
}

// passTargetPlayer holds the six player values the pass-target pick reads for
// one lineup slot.
type passTargetPlayer struct {
	energy float64 // live energy (+0x24)
	d64    float64 // 2P‰ base (+0xD64)
	d80    float64 // 3P‰ (+0xD80)
	d90    float64 // 2pt composite (+0xD90)
	db0    float64 // 3pt composite (+0xDB0)
	dc8    float64 // AST per 48 (+0xDC8)
}

// passTargetSpillThreshold and passTargetSpillScale (9/11 and 11/9 in the
// binary's .rdata) widen the draw range when the four cumulative weights pass the
// threshold. A draw that lands above the last weight picks no target.
const (
	passTargetSpillThreshold = 0.8181818181818182
	passTargetSpillScale     = 1.222222222222222
)

// passTargetWeights is the deterministic part of FUN_004e2ad0, the pass-target
// pick. players[s-1] is lineup slot s, and curSlot is the ball handler's slot.
// Each player's scoring volume is (3P‰·composite3 + 2P‰·composite2)·0.001. Every
// slot except curSlot gets weight AST48·min(energy weight, 1) / (team volume −
// its own volume). It returns the four running sums of those weights in slot
// order and the slot each sum belongs to. A curSlot outside 1..5 drops slot 5.
func passTargetWeights(players [5]passTargetPlayer, curSlot int) (cum [5]float64, slots [4]int) {
	var vol [6]float64
	for s := slotPG; s <= slotC; s++ {
		p := players[s-1]
		vol[s] = p.d80*p.db0*dat66be10 + vol[s-1] + p.d64*p.d90*dat66be10
	}
	k := 0
	for s := slotPG; s <= slotC && k < len(slots); s++ {
		if s == curSlot {
			continue
		}
		p := players[s-1]
		own := vol[s] - vol[s-1]
		cum[k+1] = p.dc8*bucket3E88Initial(p.energy)/(vol[slotC]-own) + cum[k]
		slots[k] = s
		k++
	}
	return cum, slots
}

// selectPassTarget picks the slot the ball handler passes to, or 0 for no pass.
// Its one draw comes from FUN_005c6100 and reads r.Raw(), so a replay logs api
// "raw", the form the JSB draw log matches. The draw spans [0, 1), widened to
// [0, total·11/9) when the total weight passes 9/11. A draw above the total picks
// no target.
func selectPassTarget(players [5]passTargetPlayer, curSlot int, r *rng.RNG) int {
	cum, slots := passTargetWeights(players, curSlot)
	scale := 1.0
	if passTargetSpillThreshold < cum[4] {
		scale = cum[4] * passTargetSpillScale
	}
	roll := float64(r.Raw()) * (1.0 / (rng.RawMax + 1)) * scale
	target := 0
	for k := 1; k <= 4; k++ {
		if roll <= cum[k] && cum[k-1] < roll {
			target = slots[k-1]
		}
	}
	return target
}

// passTargetInputsFor reads the pass-target inputs for the on-court five by
// slot. The engine stand-ins are computeD64Base for the 2P‰ base (JSB stores an
// int), D80, twoPtBucketWeight, threePtBucketWeight and DefAST48. A slot with no
// player keeps zero inputs.
func passTargetInputsFor(players []onCourt) [5]passTargetPlayer {
	var in [5]passTargetPlayer
	for _, p := range players {
		if p.slot < slotPG || p.slot > slotC {
			continue
		}
		in[p.slot-1] = passTargetPlayer{
			energy: float64(p.energy),
			d64:    computeD64Base(p),
			d80:    float64(p.D80),
			d90:    twoPtBucketWeight(p),
			db0:    threePtBucketWeight(p),
			dc8:    p.DefAST48,
		}
	}
	return in
}
