package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// matchupQuality reimplements the deterministic 4-phase Matchup Quality
// Calculator (FUN_004e3860). Its output feeds the play-outcome selector as the
// "net advantage" that drives the and-one bucket weight.
//
// J24 Phase 3/4 note: Phase 3 sums per-game defender aggregates — a MATCHED
// term (struct +0xDC8, keyed on the ball-handler's covered slot) and a static
// per-depth-chart NON-MATCHED term (struct +0x350, bundle-baked NonMatchedTerm,
// live as of J25 — backup/assemble.go computeNonMatchedTerm) — and Phase 4
// adds the CEngine+0x33F0 accumulator, still stubbed to 0. J26 REFUTED the
// earlier "coaching-gated / .lge +0x12c strategy-field pin" reading: the gate
// is NOT coaching — see the phase4Accumulator comment below.
func matchupQuality(bh onCourt, passSlot int, defenders []onCourt, leagueAST48ByPos [6]float64, offFlags, defFlags [6]bool) float64 {
	// Phase 1 — rating normalization (composite defaults to 50 when zero).
	composite := bh.FGP
	if composite <= 0 {
		composite = 50
	}
	normalized := float64(composite)*0.2 - 9.9

	// Phase 2 — fatigue factor (the ball-handler's live energy).
	fatigue := fatigueFactor(bh.energy)

	// Phase 3 — defender loop (RE §5). The MATCHED defender (covering the pass-
	// target slot, +0xDC8) contributes (DefAST48 − leagueAST48[pos])·0.8·fatigue;
	// every NON-MATCHED defender contributes its static per-depth-chart +0x350
	// (bundle-baked NonMatchedTerm), scaled by fatigue. teamWeight stays 1.0 (no
	// §6 pin scales the non-matched arm; the accumulated shape is preserved).
	//
	// The MATCHED slot is passSlot, the pass-target slot selectPassTarget drew for
	// this trip. A pass target of 0 (no pass) is floored to slot 1 here, as JSB
	// floors it inside this routine. The artifact's PG-slot weight-gate (weight=0
	// if param_1==1) and skip-self remain unported: param_1 (possession-context
	// flag) has no sim counterpart, and teamWeight=1.0 keeps every non-matched
	// defender weighted. The non-matched arm is LIVE as of J25 (NonMatchedTerm =
	// the FUN_00561c00 +0x350 bake, computed at bundle-assembly time —
	// backup/assemble.go computeNonMatchedTerm).
	var accumulated float64
	const teamWeight = 1.0    // no §6 .rdata pin overrides 1.0
	const matchedWeight = 0.8 // §6 pin 0x669E78
	if passSlot < slotPG {
		passSlot = slotPG
	}
	for _, d := range defenders {
		if d.slot == passSlot {
			accumulated += (d.DefAST48 - leagueAST48ByPos[d.slot]) * matchedWeight * fatigue
		} else {
			accumulated += d.NonMatchedTerm * fatigue * teamWeight
		}
	}

	// Phase 4 accumulator (FUN_004e45a0, CEngine+0x33F0) — now IMPLEMENTED and
	// consuming the flag params. Gate: skip entirely when the ball-handler's own
	// slot is usage-dominant (offFlags[bh.slot]). Otherwise add each defender's
	// positive NonMatchedTerm (+0x350) when that defender's slot is usage-dominant
	// (defFlags[d.slot]). Raw sum: no fatigue scaling, no teamWeight, positive terms
	// only. The matched defender is NOT excluded — Phase 3 consumes its DefAST48
	// term; Phase 4 separately consumes its NonMatchedTerm (intentional double-count,
	// RE §3). Flag provenance: FUN_004e04e0 writes {0,4} only (J26 re-trace).
	//
	// Production impact THIS phase: none. Both live call sites pass [6]bool{}, so
	// no defFlags[d.slot] is true and phase4 == 0. Phase 4 goes live in Phase 3.
	var phase4 float64
	if !offFlags[bh.slot] {
		for _, d := range defenders {
			if defFlags[d.slot] && d.NonMatchedTerm > 0 {
				phase4 += d.NonMatchedTerm
			}
		}
	}
	return (accumulated + phase4 - normalized) * 0.2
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
