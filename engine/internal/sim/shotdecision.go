package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// Make-value calibration constants. The decompile assembles shot_value on a
// per-mille scale (the make roll compares it to rand_int(1,1000)) using
// league_baseline (CEngine+0x6638) and per-player per-game bases (player[+0xD64]
// 2pt, +0xD68 FT).
//
// league_baseline's true identity is NOT a shooting percentage — it is the
// league's 2-point attempts per 48 player-minutes: bucket 0 (ALL positions) of
// the 6-double-per-stat table FUN_004385f0 writes at CEngine+0x6638, computed
// as (Σ2PA / ΣMIN) × 48 over qualifying players (ratio of accumulated sums, not
// a mean of per-player rates — see the write loop, jsb560_decompiled.c
// :27124-27175, e.g. pdVar11[0xc] = (Σ2PA/ΣMIN)×_DAT_00669ed0 at :27131).
// Qualifying players are .plr records 1-959 with MIN > 2×GP. Consumption sites
// confirm the identity byte-for-byte: 2pt normal shot_value divides by
// *(double*)(param_1+0x6638) at :93886-93887; the 3pt path multiplies it by 1.5
// at :94025 to form the net DIVISOR (baseline×1.5), NOT the make value —
// shotValue3pt() adds net×500/(baseline×1.5) and a block term to d80, so 3pt DOES
// take net advantage, ~1.5× weaker than 2pt (corrected 2026-07-17 per
// jsb-native/re-artifacts/jsb-J24-3pt-consumption-RE-20260717.md §2).
// (Prior comment here mislabeled +0x6638 "the historical league-wide 2P%";
// corrected 2026-07-12 per jsb-native/00_MASTER_REFERENCE.md and the J5
// RE artifact's offset row-map — both pin +0x6638 as the 2PA/48 row, and the
// true 2P%/FG% table lives at a different offset, +0x6698.)
//
// The baseline is now assembled ONCE per snapshot at bundle-build time
// (backup.ToBundle's computeLeagueShotBaseline, over raw .plr records 1-959 —
// NOT the bundle's player list, a different and larger population) and
// carried on bundle.Bundle.LeagueShotBaseline; gameloop.go copies it onto
// gameState.shotBaseline, read here via shotBaselineOrFallback (state.go).
// leagueBaselineFallback is the documented fallback when a snapshot has no
// qualifying records (e.g. a synthetic test bundle that never wired
// LeagueShotBaseline): it is the prior .sco-calibrated stand-in (ADR-0045):
// 2pt% ≈ 49.8% and 3pt% ≈ 37.2% (fallback = sco 3pt% × 666.7 ≈ 248, derived
// under the pre-2026-07-17 model where baseline×1.5 was taken as the 3pt make
// value; under the corrected §2 formula baseline×1.5 is the net DIVISOR and d80
// carries the make level, so that derivation no longer holds and 250 is
// unverified against the corrected formula — test-only path, not re-derived
// here) — a different scale than the true ~19.78 (IBL5.plr)
// 2PA/48 volume-rate value, since it was fit to reproduce output shooting-%,
// not to be a faithful port of the raw attempt-rate. fgpToPermille shares
// that calibration.
const (
	leagueBaselineFallback = 250.0 // per-mille stand-in (sco-implied); its ×1.5 is the 3pt net DIVISOR, not the make value (corrected 2026-07-17); 250 unverified vs corrected formula, test-only path
	fgpToPermille          = 9.4   // base 2pt make = FGP × this (calibrated to 2pt% ≈ 50%)
	ftpToPermille          = 10.0  // FT make = FTP × this  (FTP 75 → 750‰)

	netToShotValue   = 500.0 // _DAT_00669ef0 (0.5) × _DAT_0066ac40 (1000.0)
	shotClock2ptMult = 1.3333333333333333
	clutchScale      = 0.01
	clutchOffset     = 0.98
)

// base2ptFallback returns fgp × fgpToPermille — the FGP-rating stand-in used
// when a player's real-life D64/D60 is zero (no prior-season 2PA data, e.g.
// rookies or DB-built bundles). Mirrors shotBaselineOrFallback: the faithful
// real-life value takes precedence; the rating stand-in is the degraded path.
func base2ptFallback(fgp int) float64 { return float64(fgp) * fgpToPermille }

// blockMod is the per-shot block-modifier: (5×leagueBlk48 − defBlkSum) × 500 / (5×b)
// where b = baseline×1.5 for 3pt or baseline for 2pt. Positive when the defending
// lineup blocks less than league average; negative when they block more. Zero when
// leagueBlk48=0 (unwired bundle: the cap in defBlkSum already forces defBlkSum=0,
// so (0-0)×500/... = 0).
func blockMod(b, leagueBlk48, defBlkSum float64) float64 {
	if b <= 0 {
		return 0
	}
	return (5*leagueBlk48 - defBlkSum) * netToShotValue / (5 * b)
}

// computeD64Base returns the putback-adjusted 2P‰ base (JSB player[+0xD64]). A
// bundle built from a .plr carries JSB's integer value in bh.D64 (backup
// firstPass, the FUN_004cfa50 port pinned by row pl-0007), and that value wins.
// A bundle without it (DB-built, rookie, or no league table) gets the stand-in
// below, built at shot-time from the ball-handler's real-life shot
// distribution. JSB can also store a D64 of 0, which this cannot tell apart
// from a missing value, so such a player gets the stand-in. D90 is the
// twoPtBucketWeight composite (JSB +0xD90 Branch-A cold composite) and D88 is the
// per-48 2PA rate — "D88/D90 already exist in bucketweights" (RE §6.3). The
// plan-architect's annotation "D90=3GA/MIN×48" was wrong; it read threePtBucketWeight
// (line 261) instead of the D90 composite (line 214). Falls back to
// base2ptFallback(fgp) when D60==0 (no real-life 2PA data), RealLifeMIN==0, or the
// formula floors (bucket-weight D90≤0 or d64≤0).
func computeD64Base(bh onCourt) float64 {
	if bh.D64 != 0 {
		return float64(bh.D64)
	}
	if bh.D60 == 0 || bh.RealLifeMIN <= 0 {
		return base2ptFallback(bh.FGP)
	}
	twoPA := bh.RealLifeFGA - bh.RealLife3GA
	if twoPA < 0 {
		twoPA = 0
	}
	d88 := per48Min(twoPA, bh.RealLifeMIN)
	d90 := twoPtBucketWeight(bh)
	if d90 <= 0 {
		return base2ptFallback(bh.FGP)
	}
	d64 := float64(bh.D60) * (4*d90 - d88) / (3 * d90)
	if d64 <= 0 {
		return base2ptFallback(bh.FGP)
	}
	return d64
}

// twoPtValueInputs holds what the 2pt make value reads besides the shooter.
//
//   - net is the net advantage and mq the matchup quality of the play.
//   - putback selects the putback form, which reads D60 in place of D64 and net.
//   - homeShift is the home-court shift on D64 (hcaShotShift).
//   - clutch, period and scoreDiff feed applyClutch.
//   - baseline is the per-snapshot league 2PA/48 (gameState.shotBaseline).
//   - leagueBlk48 and defBlkSum feed the block term.
type twoPtValueInputs struct {
	net, mq                          float64
	putback                          bool
	homeShift                        int
	clutch, period, scoreDiff        int
	baseline, leagueBlk48, defBlkSum float64
}

// shotValue2pt assembles the 2pt make value the make roll reads, in JSB's
// order of operations.
//
//  1. The raw value v. A putback takes D60 × 4/3 (putbackValue2pt). Any other
//     shot takes ((net × 0.5) / baseline) × 1000 + (D64 + homeShift), with D64
//     from computeD64Base.
//  2. applyClutch scales v alone in the clutch window.
//  3. v is truncated to an integer.
//  4. The block term ((5 × leagueBlk48 − defBlkSum) × 0.5) / (5 × baseline)
//     and the flow term (mq × 0.25) / d88 join it on the 0..1 scale:
//     (block + trunc(v) × 0.001) + flow. d88 is the shooter's per-48 2PA rate,
//     and the flow term is 0 when that rate is 0.
//  5. The sum × 1000 is truncated to the integer make value.
//
// Both forms take the block and flow terms.
func shotValue2pt(bh onCourt, in twoPtValueInputs) float64 {
	var v float64
	if in.putback {
		v = putbackValue2pt(bh)
	} else {
		v = in.net*0.5/in.baseline*1000 + (computeD64Base(bh) + float64(in.homeShift))
	}
	v = applyClutch(v, in.clutch, in.period, in.scoreDiff)

	var flow float64
	if bh.RealLifeMIN > 0 {
		twoPA := bh.RealLifeFGA - bh.RealLife3GA
		if twoPA > 0 {
			if d88 := per48Min(twoPA, bh.RealLifeMIN); d88 > 0 {
				flow = in.mq * 0.25 / d88
			}
		}
	}
	var block float64
	if in.baseline > 0 {
		block = (in.leagueBlk48*5 - in.defBlkSum) * 0.5 / (in.baseline * 5)
	}
	return float64(int((block + float64(int(v))*0.001 + flow) * 1000))
}

// putbackValue2pt is the raw value of a putback (OReb-continuation) 2pt shot:
// player[+0xD60] × 4/3, with no net term. shotValue2pt adds the clutch, block
// and flow terms to it. Uses D60 (the raw 2P‰, not the putback-adjusted D64).
// Falls back to base2ptFallback(fgp) when bh.D60==0 (no real-life data).
func putbackValue2pt(bh onCourt) float64 {
	base := base2ptFallback(bh.FGP)
	if bh.D60 > 0 {
		base = float64(bh.D60)
	}
	return base * shotClock2ptMult
}

// threePtBaselineMult scales the league 2PA/48 baseline into the 3pt net divisor.
const threePtBaselineMult = 1.5000000000000002

// shotValue3pt assembles the 3-point make value in whole 3P‰ points:
//
//  1. v = int(net×0.5/b×1000 + d80), with b = baseline×1.5.
//  2. v += homeShift (the same whole-point home-court shift the 2pt value uses).
//  3. block = (leagueBlk48×5 − defBlkSum)×0.5 / (b×5).
//  4. sv = int((block + v×0.001)×1000).
//
// d80 is the player's projected 3P‰ (0 with no 3pt attempts). A positive net
// term can still make the value positive. The 3pt value takes no clutch and no
// flow term.
func shotValue3pt(net float64, d80, homeShift int, baseline, leagueBlk48, defBlkSum float64) float64 {
	b := baseline * threePtBaselineMult
	if b <= 0 {
		return float64(d80 + homeShift)
	}
	v := int(net*0.5/b*1000+float64(d80)) + homeShift
	block := (leagueBlk48*5 - defBlkSum) * 0.5 / (b * 5)
	return float64(int((block + float64(v)*0.001) * 1000))
}

// shotValueFT is the per-attempt free-throw value, per-mille. A player with the
// FUN_004cfa50 block shoots at its +0xD68, the projected FTM/FTA, as JSB does at
// 0x4da06d and 0x4da24f. That holds at 0 too. Any other player (DB-built
// bundle, no real-life minutes) shoots at the FTP rating.
func shotValueFT(p onCourt) float64 {
	if p.Composites {
		return float64(p.D68)
	}
	return float64(p.FTP) * ftpToPermille
}

func absInt(n int) int {
	if n < 0 {
		return -n
	}
	return n
}

// clutchMultiplier is clutch_rating × 0.01 + 0.98 (range 0.98–1.03).
func clutchMultiplier(clutch int) float64 {
	return float64(clutch)*clutchScale + clutchOffset
}

// applyClutch scales the raw 2pt value v by the clutch multiplier, but only in
// the clutch window: period 4 or later AND score differential within 5 points.
// shotValue2pt calls it before the block and flow terms join. The 3pt path
// applies no clutch multiplier.
func applyClutch(shotValue float64, clutch, period, scoreDiff int) float64 {
	if period >= 4 && absInt(scoreDiff) < 6 {
		return clutchMultiplier(clutch) * shotValue
	}
	return shotValue
}

// shotVarietyRowLen is the width of one shooter's row in the shot-variety
// tracker: one byte per roll bucket, 0 = free, 1 = used.
const shotVarietyRowLen = 100

// shotVarietyRow is one shooter's shot-variety tracker row. The game keeps one
// row per player identity across shots, so a bucket used by one roll is
// skipped by the next rolls until the row resets.
type shotVarietyRow [shotVarietyRowLen]byte

// shotDecision is the faithful 5.60 field-goal make roll with shot variety
// (parity row pl-0032). The live field-goal paths reach it through
// fieldGoalMade.
//
//   - fatigue = (dfc × (1/30) + 100) × 0.01, set to 1.0 when above 1.0. dfc is
//     the shooter's base stamina. There is no clamp on a negative dfc.
//   - The window top is ((5 − consistency) / 2) × span − 1 in integer math,
//     raised to 3 when below 3. The window is buckets 0..top. JSB has no upper
//     limit and reads past the row, into the next shooter's. The port stops at
//     the last bucket of the row. No recorded JSB roll gets that far.
//   - When every bucket in the window is non-zero, the window resets to zero.
//     Bytes above the window keep their values.
//   - The roll loop draws roll = randInt(1000) and maps it to the bucket
//     (roll − 1) / (1000 / (top + 1)), truncated. It redraws while that bucket
//     holds 1, then marks it 1.
//   - The shot is made when shotValue × fatigue ≥ the last roll.
//
// shotValue is the integer make value the caller passes; span is the caller's
// per-shooter window multiplier. row is updated in place.
func shotDecision(shotValue, span, consistency, dfc int, row *shotVarietyRow, r *rng.RNG) bool {
	fatigue := (float64(float64(dfc)*(1.0/30)) + 100) * 0.01
	if fatigue > 1.0 {
		fatigue = 1.0
	}
	top := (5-consistency)/2*span - 1
	if top < 3 {
		top = 3
	}
	if top >= shotVarietyRowLen {
		top = shotVarietyRowLen - 1
	}
	full := true
	for i := 0; i <= top; i++ {
		if row[i] == 0 {
			full = false
		}
	}
	if full {
		for i := 0; i <= top; i++ {
			row[i] = 0
		}
	}
	bucketWidth := 1000.0 / float64(top+1)
	var roll, bucket int
	for {
		roll = randInt(r, 1000)
		bucket = int(float64(roll-1) / bucketWidth)
		if row[bucket] != 1 {
			break
		}
	}
	row[bucket] = 1
	return float64(shotValue)*fatigue >= float64(roll)
}

// shotVarietySpan is the window multiplier the field-goal make roll passes to
// shotDecision: the integer part of the 2PA/48 rate plus the 3PA/48 rate on a
// 2-point attempt, and of the 2-point bucket weight plus the 3PA/48 rate on a
// 3-point attempt.
func shotVarietySpan(p onCourt, st result.ShotType) int {
	if st == result.ShotThree {
		return int(twoPtBucketWeight(p) + threePtBucketWeight(p))
	}
	return int(twoPARate(p) + threePtBucketWeight(p))
}

// fieldGoalMade is the live field-goal make roll. It truncates the make value
// to an integer, as the game does before the roll, and runs shotDecision on
// the shooter's shot-variety row for this game (created at zero on the
// shooter's first attempt). span comes from shotVarietySpan.
func (gs *gameState) fieldGoalMade(shooter onCourt, shotValue float64, span int) bool {
	if gs.shotVariety == nil {
		gs.shotVariety = map[int]*shotVarietyRow{}
	}
	row := gs.shotVariety[shooter.PID]
	if row == nil {
		row = new(shotVarietyRow)
		gs.shotVariety[shooter.PID] = row
	}
	return shotDecision(int(shotValue), span, shooter.Consistency, shooter.Stamina, row, gs.rng)
}

// rollMake performs the final make/miss roll: effective = shot_value × fatigue;
// made if effective ≥ randInt(1000). Only free throws still call it; they
// pass their own energy-based fatigue. Field goals go through fieldGoalMade.
// The roll is one raw draw through randInt, so a replay logs it under
// sim.randInt, the same way the field-goal roll in shotDecision draws.
func rollMake(shotValue, fatigue float64, r *rng.RNG) bool {
	effective := shotValue * fatigue
	roll := randInt(r, 1000) // 1..1000
	return effective >= float64(roll)
}
