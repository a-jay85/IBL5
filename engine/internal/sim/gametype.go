package sim

import "github.com/a-jay85/IBL5/engine/internal/bundle"

// Game-type-gated effects (JSB CEngine+0x63b4). PR7 implements the two in-engine,
// per-game effects gated on the PLAYOFF type; all other gated behaviors
// (season-record/stat/career/confidence/conditioning) are between-game
// persistence concerns handled outside this pure transform. ASG (5/6) zeroes the
// home-court-advantage magnitude (see hcaDelta below) and takes no coaching
// adjust on the break roll (see transitionOpening).
const (
	// playoffNetMultiplier amplifies the net advantage in playoff games: net × 1.25
	// when game_type==4, else ×1.0 (jumpshot.exe 0x4d93da). JSB applies it after the
	// fast-break and half-court nets join, so it scales netAdvantage and
	// transitionNet, for twos and threes.
	playoffNetMultiplier = 1.25

	// playoffFastBreakSub is the playoff "special_sub" subtracted from the
	// fast-break trigger threshold (00_MASTER_REFERENCE.md L880-896:
	// triggers = roll ≤ TransOff + coaching_mod − special_sub; special_sub=1 iff
	// game_type==4, confirmed at possession_handler_RAW.c:185). coaching_mod is
	// strategyAdjust (transition.go) and is 0 under neutral coaching, where the
	// playoff trigger is roll ≤ TransOff − 1 and fast breaks fire less often.
	playoffFastBreakSub = 1

	// hcaMagnitude is the home-court-advantage delta (CEngine+0x18B58 = 0.2,
	// 00_MASTER_REFERENCE.md L657 "Home Court Advantage": set in the engine
	// constructor FUN_004cee00). It is applied at the three HCA sites as
	// (team×2−3)×0.2 → +0.2 for the home team, −0.2 for the away team. ASG init
	// overwrites the magnitude to 0.0 (L669) — HCA is neutralized for all-star
	// games. The three HCA legs this engine models (leg B: raw foul base; leg C:
	// raw offQ divisor; leg D: and-one — all at decompile :97157-97163) are wired
	// in possession.go / bucketweights.go. The 2pt weight takes no HCA term
	// (playBuckets).
	hcaMagnitude = 0.2

	// hcaSite2BasisScale converts the raw ±0.2 HCA delta (5.60 native e88 units,
	// where the made-shot bucket is O(1)) onto the engine's twoPtBucketWeight basis
	// — the admitted VALIDATION-PHASE stand-in composite at O(10s) (≈16.5 under
	// default ratings; bucketweights.go). Raw 0.2 on that basis is ~1.2%, but the
	// faithful proportional made-bucket effect (J16 e88 += s·0.2, where e88 is O(1))
	// is ~10%; scaling by this factor preserves the proportion across the basis
	// change. It is the SINGLE margin dial — tuned on the archive harness (1-D
	// search) so the engine's gt=2 home margin matches the PAIRED .sco value measured
	// on the SAME games (2.85 → engine 3.332 vs .sco 3.319, gap +0.014). The target is
	// that paired .sco margin (≈3.32), NOT the pooled-corpus 4.12 — which has no
	// runnable instrument here; see the J15 program's paired-comparator note.
	//
	// It applies ONLY to the rating-path and-one stand-in (halfCourtAndOneWeight,
	// leg D when the bucket-3 chain cannot run; e90 = param_6·0.25 + e88, which
	// inherits e88's +hca). It once also fed a 2pt made-shot addend (leg A), but
	// FUN_004e1ba0's HCA block never touches the 2pt weight, so that addend is
	// gone. The FOUL legs use the RAW ±0.2: the foul base (leg B, e80 −= s·hca) and
	// the offensive-quality divisor (leg C, offQ −= s·hca per player) are built on
	// the faithful CEngine per-48 basis (leagueTOV48 = 3.353143 IS the 5.60 value,
	// teamquality.go), so the decompile's raw 0.2 is already in-basis there — scaling
	// them by ~2.85× would over-apply HCA and drive the foul ratio absurd. The
	// transition path takes the raw legs too, and no scaled stand-in addend.
	hcaSite2BasisScale = 2.85
)

// engineInit is the game state the JSB engine constructor (FUN_004cee00) sets
// before the first possession, field by field as capture pl-0006 records it.
// The constructor reads no ratings and draws no randoms, so every field is a
// fixed value.
//
// hcaDelta reads hcaGuard and hcaMagnitude, and periodOpeningOutcome reads
// fastBreakArmed. The other three fields have no Go reader. deadBallFlag (+0x6300)
// is rewritten at the start of every possession before anything reads it.
// flag3400 (+0x3400) has no sim reader. scratchRand3 (+0x4C00) is a per-event
// scratch random that the constructor leaves at zero.
type engineInit struct {
	hcaGuard       bool    // +0x4C18: home-court advantage applies
	hcaMagnitude   float64 // +0x18B58: home-court delta size
	fastBreakArmed bool    // +0x4BE4: the first possession finds the fast-break flag set
	deadBallFlag   bool    // +0x6300
	flag3400       bool    // +0x3400
	scratchRand3   float64 // +0x4C00
}

// newEngineInit returns the constructor's game state. ASG init later zeroes
// the magnitude; hcaDelta applies that through isASG.
func newEngineInit() engineInit {
	return engineInit{
		hcaGuard:       true,
		hcaMagnitude:   hcaMagnitude,
		fastBreakArmed: true,
		deadBallFlag:   true,
		flag3400:       true,
		scratchRand3:   0,
	}
}

// teammateTermScale is the teammate-term factor's per-point scale (FUN_004cfa50
// at 0x4d1873): 1/6000 in every game type. FUN_004cfa50 also holds a 0.00025
// playoff branch (0x4d1862), but a scheduled game never takes it: the caller
// runs FUN_004cfa50 at 0x5b4f6a and stores the playoff game type after it, at
// 0x5b4f78. All 86 games of the recorded 07-08 playoffs replay with 1/6000.
const teammateTermScale = 0.00016666666666666666

// teammateTermFactors ports FUN_004cfa50's per-game factor on every player's
// NonMatchedTerm. Each team sums Exp × Intangibles over its game roster. The
// gap times the scale, halved, is added to 1 for team a and taken from 1 for
// team b, so the more seasoned team's good terms grow and bad ones too.
func teammateTermFactors(a, b []bundle.Player) (fa, fb float64) {
	sum := func(ps []bundle.Player) (s float64) {
		for _, p := range ps {
			s += float64(p.Exp * p.Intangibles)
		}
		return s
	}
	x := float64((sum(a)-sum(b))*teammateTermScale) * 0.5
	return x + 1.0, 1.0 - x
}

// scaleTeammateTerms multiplies the team's NonMatchedTerm values by f in every
// copy of its players the game loop reads.
func (t *teamState) scaleTeammateTerms(f float64) {
	for i := range t.players {
		t.players[i].NonMatchedTerm *= f
	}
	for i := range t.roster {
		t.roster[i].NonMatchedTerm *= f
	}
	for pid, p := range t.playerByPID {
		p.NonMatchedTerm *= f
		t.playerByPID[pid] = p
	}
}

// isPlayoff reports whether the game type is a playoff game (the only type that
// triggers the net×1.25 amplifier and the fast-break special_sub).
func isPlayoff(gt bundle.GameType) bool { return gt == bundle.GameTypePlayoff }

// isASG reports whether the game type is an all-star game (5/6). ASG zeroes the
// home-court-advantage magnitude (00_MASTER_REFERENCE.md L669), so isASG gates
// hcaDelta to 0 and the symmetric (no-HCA) path is restored.
func isASG(gt bundle.GameType) bool {
	return gt == bundle.GameTypeAllStarA || gt == bundle.GameTypeAllStarB
}

// hcaDelta is the per-team home-court-advantage delta for the given game type:
// +hcaMagnitude for the home team, −hcaMagnitude for the away team, and 0 for
// either team in an ASG (where the magnitude is zeroed). It feeds all three modeled
// HCA legs at the play-outcome selector (decompile :97157-97164,
// param_5==1; 00_MASTER_REFERENCE.md L657-712 site table):
//   - leg D (e90 and-one): inherits e88's +delta (raw on the ported chain,
//     +delta·hcaSite2BasisScale on the rating-path stand-in).
//   - leg B (site-2 e80): the foul BASE loses raw delta before the factor (ANTI-home).
//   - leg C (site-3 offQ): each offensive player's offQuality term loses raw delta,
//     shrinking the foul divisor for the home team so the coupling factor moves off 1
//     toward sign(defQ−baseline) — pro-home only for a strong-steal defense (defQ >
//     baseline), anti-home otherwise.
//
// Net foul effect: leg B (±delta on the ~3.35 base, ~6%) DOMINATES leg C (±delta on
// the coupling factor, sub-1%) by ~an order of magnitude (measured ≈6.5×, the defQ cap
// keeps leg C bounded), so the foul bucket nets ANTI-home (home draws slightly FEWER
// fouls, ratio ~0.91) regardless of leg C's sign. This is NOT a bug — the home MARGIN
// is a SCORING phenomenon carried by legs A/D, not a foul-drawing one; the real .sco
// pro-home FTA split is an emergent (home-lead-driven) effect this per-possession
// bucket does not model. The transition path takes the same raw delta.
func hcaDelta(gt bundle.GameType, isHome bool) float64 {
	ei := newEngineInit()
	if isASG(gt) || !ei.hcaGuard {
		return 0
	}
	if isHome {
		return ei.hcaMagnitude
	}
	return -ei.hcaMagnitude
}

// hcaShotScale turns the home-court magnitude into whole 2P‰ points on D64.
const hcaShotScale = 26.666666666666664

// hcaShotShift is the home-court shift on the 2pt base D64 for the offense:
// trunc(magnitude × hcaShotScale), added for the home team and taken away for
// the away team. The default magnitude 0.2 gives 5. It is 0 in an ASG, where
// the magnitude is zeroed, and when the home-court guard is off.
func hcaShotShift(gt bundle.GameType, isHome bool) int {
	ei := newEngineInit()
	if !ei.hcaGuard {
		return 0
	}
	mag := ei.hcaMagnitude
	if isASG(gt) {
		mag = 0
	}
	shift := int(mag * hcaShotScale)
	if isHome {
		return shift
	}
	return -shift
}
