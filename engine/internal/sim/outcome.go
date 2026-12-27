package sim

import (
	"math"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// outcomeCode is the shot-PATH the play-outcome selector returns (the two-stage
// model: this picks the path; shot_decision later rolls make/miss inside the
// 2pt/3pt paths). It is NOT a make/miss result.
type outcomeCode int

// The live JSB 5.60 path-code map (bucket loop jsb560_decompiled.c:97179-97196,
// live trace ~/claude-plans/_reports/2026-11-16-jsb-tov-trace.md): 1 = 2pt
// attempt, 2 = 3pt attempt, 3 = foul (every return goes to the foul handler at
// 0x4d9ea2), 4 = turnover (10% offensive fouls, the rest split by the steal roll).
// Code 5 (outcomeOverride) is JSB's injury event (resolveInjury).
// And-ones come only from a fouled made shot: the code-1 made-2 roll
// (FoulSiteAndOneMadeTwo) or the code-2 made-3 1% roll (FoulSiteAndOne).
const (
	outcome2pt      outcomeCode = 1 // 2-point attempt (make/miss rolled after)
	outcome3pt      outcomeCode = 2 // 3-point attempt (make/miss rolled after)
	outcomeFoul     outcomeCode = 3 // foul handler: shooting or non-shooting FTs, no field-goal attempt
	outcomeTurnover outcomeCode = 4 // turnover path: offensive foul, steal, or plain turnover
)

// outcomeInputs holds the four play-outcome bucket weights. They are assembled in possession.go / transition.go from the
// faithful bucket-weight helpers (bucketweights.go, teamquality.go): 2pt = the
// recovered +0xD90 Branch-A offensive-rate composite (O(10s), net-free, dominant
// so field goals stay the majority path); 3pt = the 2pt composite × 3pt propensity;
// foul (code 3) = matchup×0.25 + made-rate, floored to 0.03; turnover (code 4) =
// foulBucketWeight, the 0.6 floor modulated by the team-quality divisor (foul/offQ)×(defQ − teamDef×5/6) and the
// site-2 HCA nudge. Home-court advantage is applied at the two modeled JSB sites in
// the assembly: site 2 adds +hcaDelta to the 2pt bucket and (inside
// foulBucketWeight) subtracts it from the foul bucket; site 3 shrinks the home
// offQuality divisor, growing the home foul bucket — the dominant home-favorable
// term. weight() clamps any negative bucket to 0; the selector is HCA-agnostic (the deltas live in the assembly, as in JSB's
// selector).
type outcomeInputs struct {
	twoPtWeight    float64
	threePtWeight  float64
	foulWeight     float64
	turnoverWeight float64
	// overrideRating and overrideArmed feed the selector's code-5 gate: the
	// ball handler's injury rating (bundle.Player.DF8, 2 to 5 in the native
	// capture) and the game-level switch that arms the gate. The switch is on
	// in every captured game, so both callers set it. A zero rating never fires.
	overrideRating int
	overrideArmed  bool
}

func (in outcomeInputs) weight(c outcomeCode) float64 {
	var w float64
	switch c {
	case outcome2pt:
		w = in.twoPtWeight
	case outcome3pt:
		w = in.threePtWeight
	case outcomeFoul:
		w = in.foulWeight
	case outcomeTurnover:
		w = in.turnoverWeight
	}
	if w < 0 {
		return 0
	}
	return w
}

// outcomeOverride is the selector's code 5. A late gate roll sets it, and so
// does the per-pass fallback roll when the path roll lands in no bucket. The
// callers send code 5 to the injury event (resolveInjury).
const outcomeOverride outcomeCode = 5

// outcomeFallbackBound is the randInt bound of the fallback code each pass
// draws right after its path roll.
const outcomeFallbackBound = 5

// outcomeOverrideBound is the randInt bound of the code-5 gate roll the
// selector takes once after its loop.
const outcomeOverrideBound = 1793

// rejectOutcome reports whether the selector loop must roll again. A putback
// (oreb) rejects 3pt and turnover. noThree rejects 3pt. A shot-clock trip
// rejects everything but 3pt and turnover. Putback and shot-clock together
// reject every code from 1 to 4, so the caller never sets both.
//
// noThree is JSB's check for play kind 5, the coach's Three call (0x4e1fae).
// Both Go callers pass false because JSB's one caller never passes 5: it picks
// a new kind from 1 to 3, or takes the 3pt itself at 0x4d8f56 and skips the
// selector. test_branch_coverage_play_kind.py in jsb-native walks every path of
// that caller (backlog #2589).
func rejectOutcome(code outcomeCode, oreb, noThree, shotClock bool) bool {
	switch {
	case oreb && (code == outcome3pt || code == outcomeTurnover):
		return true
	case noThree && code == outcome3pt:
		return true
	case shotClock && code != outcome3pt && code != outcomeTurnover:
		return true
	}
	return false
}

// pathObserver, when non-nil, receives every path the picker returns and
// whether the trip is a transition trip. Tests set it; production leaves it nil.
// It must never draw from the RNG.
var pathObserver func(code outcomeCode, transition bool)

// pathEnd is how a picked path ended, as reported to pathEndObserver.
type pathEnd uint8

const (
	pathEndFoul          pathEnd = iota + 1 // code 3 reached the foul handler
	pathEndOffensiveFoul                    // code 4 became an offensive foul
	pathEndSteal                            // code 4 became a steal
	pathEndTurnover                         // code 4 became a plain turnover
	pathEndAndOne                           // an and-one foul was charged under this pick
	pathEndForcedFoul                       // a forced-make trip sent a non-foul pick to the foul handler
	pathEndInjury                           // code 5 ran the injury event
)

// pathEndObserver, when non-nil, receives the current pick's code and how it
// ended. Tests set it; production leaves it nil. It must never draw from the RNG.
var pathEndObserver func(code outcomeCode, end pathEnd)

// observePathEnd reports a path end to pathEndObserver when a test installed one.
func observePathEnd(code outcomeCode, end pathEnd) {
	if pathEndObserver != nil {
		pathEndObserver(code, end)
	}
}

// selectOutcome is the play-outcome selector. Each pass of its loop takes one
// FUN_005c6100 roll on [0, total), where total sums all four bucket weights,
// then draws a randInt(5) fallback code. The roll picks the bucket it lands in.
// A roll that lands in no bucket keeps the fallback. The loop rolls again while
// rejectOutcome says the code is not allowed. A rejected pass spends its two
// draws, so the stream holds two draws per pass. After the loop the selector
// always draws one randInt(1793) gate roll. The result becomes code 5 when that
// roll is at most √overrideRating, the trip is no putback and overrideArmed
// holds. oreb marks a putback, noThree bars a 3pt attempt, and shotClock marks
// a shot-clock trip. weight() clamps a negative weight to 0. JSB's weights are
// never negative at the roll, so the clamp only guards Go stand-ins such as the
// BranchB diagnostic.
func selectOutcome(in outcomeInputs, oreb, shotClock, noThree, suppressW4Rescale bool, r *rng.RNG) outcomeCode {
	w1, w2, w3, w4 := in.weight(outcome2pt), in.weight(outcome3pt), in.weight(outcomeFoul), in.weight(outcomeTurnover)

	// In shot-clock mode the code-4 bucket is rescaled by the 3pt/2pt weight
	// ratio BEFORE the roll, making the effective 3pt share w2/(w2+w4'). JSB
	// gates only on (shot clock && w2 > 0); the `w1 > 0` term is a DELIBERATE Go
	// divergence: twoPtBucketWeight can legitimately return 0 (bucketweights.go,
	// the d88 <= 0 early return), where x87 fdiv yields +Inf and the roll
	// becomes NaN.
	if shotClock && !suppressW4Rescale && w2 > 0 && w1 > 0 {
		w4 = (w2 / w1) * w4
	}

	var code outcomeCode
	for {
		r.MarkBands([]float64{w1, w2, w3, w4})
		roll := float64(r.Raw()) / float64(rng.RawMax+1) * (w1 + w2 + w3 + w4)
		code = outcomeCode(randInt(r, outcomeFallbackBound))
		edge2 := w1 + w2
		edge3 := edge2 + w3
		if roll <= w1 {
			code = outcome2pt
		}
		if roll <= edge2 && w1 < roll {
			code = outcome3pt
		}
		if roll <= edge3 && edge2 < roll {
			code = outcomeFoul
		}
		if roll <= edge3+w4 && edge3 < roll {
			code = outcomeTurnover
		}
		if !rejectOutcome(code, oreb, noThree, shotClock) {
			break
		}
	}

	gate := randInt(r, outcomeOverrideBound)
	if float64(gate) <= math.Sqrt(float64(in.overrideRating)) && !oreb && in.overrideArmed {
		code = outcomeOverride
	}
	return code
}
