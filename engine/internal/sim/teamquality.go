package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// Team-quality lineup aggregators for the faithful JSB 5.60 foul bucket (J6/J16,
// 2026-07-10; site-3 HCA leg restored 2026-07-11, J15 Phase 5). The 5.60 foul
// weight e80 is coupled to a defense/offense quality factor — NOT the ADR-0082
// asymmetric two-arm stand-in it supersedes:
//
//	factor = 1 + (defQ − baseline)/offQ                       // :97163
//	defQ = Σ_{5 defenders}  STL/MIN×44   (player +0xDD0, LIVE, capped 1.5·5·stealCapLeagueSTL48)
//	offQ = Σ_{5 offense}     TOV/MIN×48   (player +0xDE0, LIVE)
//
// BASE-STRUCTURE SYMMETRY vs. the SMALL HCA LEG — these coexist:
//   - The two-arm BASE structure IS side-symmetric (Fable-confirmed, refuting the
//     ADR-0082 home-deterministic/away-stochastic stand-in): both defQ and the base
//     read only lineup ratings.
//   - BUT the small ±0.2 site-3 HCA delta is REAL (decompile :97159, param_5==1):
//     each offensive player's offQ term is reduced by s·hca at half-court — the
//     R1 rewrite over-symmetrized by stripping it. offQualityWithHCA restores it.
//     Home (hca>0) → smaller offQ → the coupling factor moves AWAY from 1 in the
//     direction of sign(defQ − baseline): leg C is pro-home only for a strong-steal
//     defense (defQ > baseline), anti-home otherwise. This is the SECONDARY foul leg;
//     the defQ cap bounds |leg C| far below leg B (foul base −hca, bucketweights.go),
//     which dominates it by ~an order of magnitude (measured ≈6.5× on the default
//     fixture, TestBucketWeights_FoulBucketHCALegs_DecompilePin), so the NET foul
//     bucket is anti-home (ratio ~0.91) regardless of leg C's sign. offQuality (no-hca)
//     is the symmetric case; offQualityWithHCA is the live path.
//     See bucketweights.go foulBucketWeight for the coupling + faithful redraw.
//
// Per-player defQ/offQ now use real career STL/TOV composites sourced from
// bundle.Player.RealLifeSTL/RealLifeTVR (J22): stlRate = STL/MIN×44, tovRate = TOV/MIN×48.
// The 0-99 STL/TVR ratings are retained as the RealLifeMIN==0 fallback (rookies, un-wired
// bundles). Only the defQ/offQ RATIO drives the shrink (both scales cancel at a balanced
// matchup — see faithful_scales_derivation_test.go); foulBucketWeight returns the foul
// LEVEL unscaled, on the faithful 5.60 e80 basis (bucketweights.go).

const (
	// leagueTOV48 is the real 5.60 league per-48 turnover mean (CEngine[+0x68D8],
	// J16 line 67 = 3.353143). offQuality's rating stand-in is normalized to reproduce
	// this mean, so a rating-ratingRefScale offense sums to 5·leagueTOV48.
	leagueTOV48 = 3.353143

	// leagueSTL48 is the real 5.60 league per-48 steal mean. J does not pin it (J16
	// pins only TOV); it is a documented real-basketball anchor: real STL:TOV ≈ 0.547
	// (steals-per-48 ≈ 1.83 vs turnovers-per-48 ≈ 3.35). It feeds stlRate's rating
	// fallback and the defQuality cap. The foul coupling baseline reads the live
	// league STL48 instead (stealCapLeagueSTL48, pinned by pl-0011).
	leagueSTL48 = 1.834

	// ratingRefScale (50 = 0-99 rating mid-scale) anchors the rating→per-48 stand-in
	// map: a mid-scale rating maps to the league per-48 mean. It CANCELS in the
	// defQ/offQ ratio for any balanced matchup, so it affects only the (rarely-binding)
	// cap and the absolute magnitude — never the shrink or the home/away symmetry.
	ratingRefScale = 50.0

	// stlComposite44 (+0xDD0 = STL/MIN×44, J6 line 51/93, PE 0x66D328) and
	// tovDivisor48 (+0xDE0 = TOV/MIN×48, J6 line 52, PE 0x669ED0) are the faithful
	// per-player composite forms. In the real path (RealLifeMIN>0) they are applied
	// per player against real minutes. In the rating stand-in fallback they are folded
	// into the pinned league means (leagueSTL48 already carries the ×44; leagueTOV48
	// the /48) — asserted by the recompute test.
	stlComposite44 = 44.0
	tovDivisor48   = 48.0

	// defQualityCapTeamMult (5.0, _DAT_00669ea0) and defQualityCapMultiplier (1.5,
	// _DAT_00669ac0) form the defQ cap ceiling defQualityCapMultiplier·defQualityCapTeamMult·leagueSTL48
	// (matchup_sub_calc_1_RAW.c, J6 line 94). With realistic ratings the cap rarely
	// binds; it is ported for faithfulness and as a boundary guard against an extreme
	// (all-max-STL) lineup driving the shrink past its redraw threshold.
	defQualityCapTeamMult   = 5.0
	defQualityCapMultiplier = 1.5
)

// stlRate returns a defender's per-44 steal composite (the +0xDD0 STL/MIN×44 form).
// When the player has real career minutes, uses real career STL/MIN×44 (J22 wiring).
// Falls back to the 0-99 rating stand-in for players with no real minutes (rookie /
// un-wired bundle); floor1 floors the rating at 1, so stlRate > 0 always.
// The RealLifeMIN > 0 guard also prevents division by zero.
func stlRate(p onCourt) float64 {
	if p.RealLifeMIN > 0 {
		// Real career steals per-44 composite — the faithful defQ signal (STL/MIN×44).
		return float64(p.RealLifeSTL) / float64(p.RealLifeMIN) * stlComposite44
	}
	// Fallback: rating stand-in for players with no real minutes (rookie / un-wired bundle).
	return floor1(p.STL) / ratingRefScale * leagueSTL48
}

// tovRate returns an offensive player's per-48 turnover composite (the +0xDE0 TOV/MIN×48 form).
// When the player has real career minutes, uses real career TVR/MIN×48 (J22 wiring).
// Falls back to the 0-99 rating stand-in for players with no real minutes. NO
// home/away term (J16 §3). floor1 floors the rating at 1, so tovRate > 0 and offQuality > 0.
// The RealLifeMIN > 0 guard also prevents division by zero.
func tovRate(p onCourt) float64 {
	if p.DE0 != 0 {
		// JSB's +0xDE0: the Confidence-projected TOV/MIN×48 after the usage
		// shrink, built by the bundle (backup usageDE0).
		return p.DE0
	}
	if p.RealLifeMIN > 0 {
		// Real career turnovers per-48 composite — the faithful offQ signal (TOV/MIN×48).
		return float64(p.RealLifeTVR) / float64(p.RealLifeMIN) * tovDivisor48
	}
	// Fallback: rating stand-in for players with no real minutes (rookie / un-wired bundle).
	return floor1(p.TVR) / ratingRefScale * leagueTOV48
}

// defQuality reimplements the 5.60 defensive composite defQ = Σ_{5 defenders}
// STL/MIN×44 (rating stand-in), capped at defQualityCapMultiplier·defQualityCapTeamMult·leagueSTL48.
// A steal-generating (disciplined) defense yields a LARGER defQ, which shrinks the
// opponent's foul bucket harder (fewer offensive fouls drawn) — the faithful sign.
func defQuality(defenders []onCourt) float64 {
	var total float64
	for _, p := range defenders {
		total += stlRate(p)
	}
	ceiling := defQualityCapMultiplier * defQualityCapTeamMult * leagueSTL48
	if total > ceiling {
		return ceiling
	}
	return total
}

// defMatchupResult is defMatchupQuality's result: the running total over the
// five defenders before the cap, the five running-sum slots after the cap,
// the value the routine returns (the last slot), and whether the cap fired.
type defMatchupResult struct {
	total  float64
	slots  [5]float64
	value  float64
	capped bool
}

// defMatchupQuality is the faithful 5.60 defensive lineup sum (parity row
// pl-0029). It takes one randInt(r, 5) draw first and never reads it. Then it
// builds a running sum over the five defenders' STL/MIN×44 values in lineup
// order. The cap is defQualityCapMultiplier·(leagueSTL48·defQualityCapTeamMult).
// When the total passes the cap, every running-sum slot is scaled by
// cap/total, so the returned last slot is (cap/total)·total. That product can
// differ from the cap in the last bit. The leagueSTL48 parameter is the live
// league value the caller reads, which hides the package const of that name.
// The live outcome step calls it through liveDefMatchupQuality.
func defMatchupQuality(stl [5]float64, leagueSTL48 float64, r *rng.RNG) defMatchupResult {
	randInt(r, 5)
	capBase := leagueSTL48 * defQualityCapTeamMult
	pre, slots, capped := cappedRunningSum(stl, capBase*defQualityCapMultiplier)
	return defMatchupResult{total: pre[4], slots: slots, value: slots[4], capped: capped}
}

// liveDefMatchupQuality is liveDefMatchupQualityLeague at the pinned league
// STL/48 (stealCapLeagueSTL48).
func liveDefMatchupQuality(defenders []onCourt, r *rng.RNG) float64 {
	return liveDefMatchupQualityLeague(defenders, stealCapLeagueSTL48, r)
}

// liveDefMatchupQualityLeague runs defMatchupQuality on the defending lineup in
// lineup order. The play-outcome selector calls it once per call, before any
// other draw it makes, so its randInt(5) lands just ahead of the bucket
// redraws and the outcome roll. The cap reads stl48, the runtime
// league STL/48 that the steal cap also reads from the same engine field.
// Each defender's rate is +0xDD0, the Confidence-projected STL/MIN×44 that
// stealRollSTL reads (capture pl-0029 logs it as dd0). The raw stlRate form
// differs whenever the projection factor is not 1.
func liveDefMatchupQualityLeague(defenders []onCourt, stl48 float64, r *rng.RNG) float64 {
	var stl [5]float64
	for i := 0; i < len(stl) && i < len(defenders); i++ {
		stl[i] = stealRollSTL(defenders[i])
	}
	return defMatchupQuality(stl, stl48, r).value
}

// offQuality reimplements the 5.60 offensive composite offQ = Σ_{offense} TOV/MIN×48
// (rating stand-in). It is the coupling DENOMINATOR: a turnover-prone offense (large
// offQ) couples its own foul bucket to defQ LESS. This is the hca=0 case,
// the symmetric path; the live path uses offQualityWithHCA.
func offQuality(offense []onCourt) float64 {
	return offQualityWithHCA(offense, 0)
}

// offQualityWithHCA is offQuality with the site-3 HCA leg (leg C) applied: each
// offensive player's TOV-rate term is reduced by the per-team hca delta (decompile
// :97159, fVar12 = offQ computed WITH the −s·hca per player when param_5==1 — the
// half-court path). Home (hca>0) → smaller offQ → the coupling factor moves away from
// 1 in the direction of sign(defQ − baseline) (pro-home only for a strong-steal
// defense; net foul is still anti-home either way because leg B dominates — see
// bucketweights.go). Uses the RAW hca (±0.2): offQuality is on
// the faithful CEngine leagueTOV48 basis, so the decompile's raw 0.2 is in-basis (do
// NOT apply hcaSite2BasisScale here — that basis-scale is for the O(10s) 2pt bucket
// only). floor1 floors TVR at 1, so with the small hca the sum stays > 0 for any
// realistic lineup; the /offQ divide is additionally guarded in foulBucketWeight.
func offQualityWithHCA(offense []onCourt, hca float64) float64 {
	terms := make([]float64, 0, 5)
	for _, p := range offense {
		terms = append(terms, tovRate(p))
	}
	return offQualityRunningSum(terms, hca, nil)
}

// offQualityRunningSum is offQualityWithHCA's arithmetic (parity row pl-0017).
// It walks terms in lineup order and keeps a running sum: slot i holds
// (terms[i] − hca) + slot i−1, starting from 0. It returns the last slot and
// writes each slot into prefix while prefix has room (nil skips the writes).
// It takes no draws and has no cap. hca is the signed per-team delta
// (hcaDelta). Capture pl-0017 pins every slot bit
// for bit.
func offQualityRunningSum(terms []float64, hca float64, prefix []float64) float64 {
	var total float64
	for i, d := range terms {
		total = (d - hca) + total
		if i < len(prefix) {
			prefix[i] = total
		}
	}
	return total
}
