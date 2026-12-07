package sim

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

func threeDefenders() []onCourt {
	return []onCourt{
		oc(slotPG, bundle.Player{Stamina: 50}),
		oc(slotSG, bundle.Player{Stamina: 50}),
		oc(slotC, bundle.Player{Stamina: 50}),
	}
}

// --- matrix #13: 4-phase deterministic; default-50 → 0.1 normalized --------

func TestMatchupQuality_DefaultComposite(t *testing.T) {
	// composite 50 → normalized 0.1 → result = (0 + 0 − 0.1) × 0.2 = −0.02.
	// The aggregates are 0 because the fixture carries zero DefAST48/
	// NonMatchedTerm and a zero league array — not because the phase is
	// unimplemented (see TestMatchupQualityPhase3 for the live-aggregate path).
	got := matchupQuality(oc(slotPG, bundle.Player{FGP: 50, Stamina: 50}), slotPG, threeDefenders(), [6]float64{}, 0)
	if math.Abs(got-(-0.02)) > 1e-9 {
		t.Errorf("matchupQuality(50) = %v, want -0.02", got)
	}
	// Deterministic: identical inputs reproduce the result exactly.
	if again := matchupQuality(oc(slotPG, bundle.Player{FGP: 50, Stamina: 50}), slotPG, threeDefenders(), [6]float64{}, 0); again != got {
		t.Errorf("non-deterministic: %v vs %v", got, again)
	}
}

// --- matrix #14: boundary — zero composite defaults to 50; fatigue cap -----

func TestMatchupQuality_Boundaries(t *testing.T) {
	// Zero composite defaults to 50 → same −0.02.
	if got := matchupQuality(oc(slotPG, bundle.Player{FGP: 0, Stamina: 50}), slotPG, threeDefenders(), [6]float64{}, 0); math.Abs(got-(-0.02)) > 1e-9 {
		t.Errorf("zero composite = %v, want -0.02 (defaults to 50)", got)
	}
	// Fatigue caps at 1.0 even for very high energy — Phase-3 aggregates are 0
	// (fixture carries zero DefAST48/NonMatchedTerm/league array), so the
	// result is unaffected and stays finite.
	if got := matchupQuality(oc(slotPG, bundle.Player{FGP: 99, Stamina: 100000}), slotPG, threeDefenders(), [6]float64{}, 0); math.IsNaN(got) || math.IsInf(got, 0) {
		t.Errorf("result not finite for huge energy: %v", got)
	}
	// fatigueFactor itself must cap at 1.0.
	if got := fatigueFactor(100000); got != 1.0 {
		t.Errorf("fatigueFactor(huge) = %v, want 1.0", got)
	}
}

// --- Phase 3: the ball handler's own lineup, matched at the pass target -----

// mate is a lineup player at slot with a distinct PID, so the skip-self check
// (by PID) skips only the ball handler.
func mate(slot, pid int, p bundle.Player) onCourt {
	p.PID = pid
	return oc(slot, p)
}

func TestMatchupQualityPhase3(t *testing.T) {
	// bh at slotSF (PID 3), FGP 60 → normalized = 60·0.2 − 9.9 = 2.1. energy 90 → fatigue 1.0.
	bh := mate(slotSF, 3, bundle.Player{FGP: 60, Stamina: 90, NonMatchedTerm: 9.0})
	lineup := []onCourt{
		mate(slotPG, 1, bundle.Player{NonMatchedTerm: 1.0, Stamina: 50}),
		mate(slotSG, 2, bundle.Player{DefAST48: 8.0, NonMatchedTerm: 2.0, Stamina: 50}), // pass target: MATCHED
		bh, // skipped: his 9.0 must not count
		mate(slotPF, 4, bundle.Player{NonMatchedTerm: -1.0, Stamina: 50}), // negative term allowed
		mate(slotC, 5, bundle.Player{NonMatchedTerm: 0.5, Stamina: 50}),
	}
	league := [6]float64{}
	league[slotSG] = 5.0
	// matched  = (8.0 − 5.0)·0.8·1.0 = 2.4
	// nonMatch = (1.0 − 1.0 + 0.5)·1.0·1.0 = 0.5
	// acc = 2.9 ; return (2.9 + 0 − 2.1)·0.2 = 0.16
	got := matchupQuality(bh, slotSG, lineup, league, 0)
	if math.Abs(got-0.16) > 1e-9 {
		t.Errorf("matchupQuality Phase3 = %v, want 0.16", got)
	}
}

// TestMatchupQualityPhase3_PGWeightGate: a ball handler in the PG slot zeroes
// every non-matched term; only the pass target's matched term counts.
func TestMatchupQualityPhase3_PGWeightGate(t *testing.T) {
	bh := mate(slotPG, 1, bundle.Player{FGP: 60, Stamina: 90})
	lineup := []onCourt{
		bh,
		mate(slotSG, 2, bundle.Player{NonMatchedTerm: 2.0, Stamina: 50}),
		mate(slotSF, 3, bundle.Player{DefAST48: 8.0, NonMatchedTerm: 4.0, Stamina: 50}), // MATCHED
		mate(slotC, 5, bundle.Player{NonMatchedTerm: 0.5, Stamina: 50}),
	}
	league := [6]float64{}
	league[slotSF] = 5.0
	// matched = (8.0 − 5.0)·0.8 = 2.4 ; non-matched weight 0
	// return (2.4 − 2.1)·0.2 = 0.06
	got := matchupQuality(bh, slotSF, lineup, league, 0)
	if math.Abs(got-0.06) > 1e-9 {
		t.Errorf("matchupQuality PG gate = %v, want 0.06", got)
	}
}

// TestMatchupQualityPhase3_NoMatchedSlot: the pass-target slot is empty, so the
// matched arm is absent and only the non-matched terms count.
func TestMatchupQualityPhase3_NoMatchedSlot(t *testing.T) {
	bh := mate(slotSF, 3, bundle.Player{FGP: 60, Stamina: 90})
	lineup := []onCourt{
		mate(slotSG, 2, bundle.Player{NonMatchedTerm: 1.0, Stamina: 50}),
		bh,
		mate(slotPF, 4, bundle.Player{NonMatchedTerm: -1.0, Stamina: 50}),
		mate(slotC, 5, bundle.Player{NonMatchedTerm: 0.5, Stamina: 50}),
	}
	league := [6]float64{}
	// nonMatch = (1.0 − 1.0 + 0.5) = 0.5 ; return (0.5 − 2.1)·0.2 = −0.32
	got := matchupQuality(bh, slotPG, lineup, league, 0)
	want := -0.32
	if math.Abs(got-want) > 1e-9 {
		t.Errorf("matchupQuality (empty pass slot) = %v, want %v", got, want)
	}
}

// TestMatchupQualityPhase3_ZeroLeagueBucket: a zero leagueAST48ByPos bucket at
// the pass-target slot makes the matched arm reduce to DefAST48·0.8·fatigue.
func TestMatchupQualityPhase3_ZeroLeagueBucket(t *testing.T) {
	bh := mate(slotSF, 3, bundle.Player{FGP: 60, Stamina: 90})
	lineup := []onCourt{
		mate(slotPG, 1, bundle.Player{DefAST48: 8.0, Stamina: 50}), // MATCHED
		bh,
	}
	league := [6]float64{}
	// matched = (8.0 − 0)·0.8·1.0 = 6.4 ; return (6.4 − 2.1)·0.2 = 0.86
	got := matchupQuality(bh, slotPG, lineup, league, 0)
	want := 0.86
	if math.Abs(got-want) > 1e-9 {
		t.Errorf("matchupQuality (zero league bucket) = %v, want %v", got, want)
	}
	if math.IsNaN(got) || math.IsInf(got, 0) {
		t.Errorf("matchupQuality (zero league bucket) not finite: %v", got)
	}
}

// TestMatchupQualityPhase3_NegativeEnergy: energy below 0 is not clamped, so
// fatigue drops below 1.0. energy −300 → (−10 + 100)·0.01 = 0.9.
func TestMatchupQualityPhase3_NegativeEnergy(t *testing.T) {
	bh := mate(slotSF, 3, bundle.Player{FGP: 50})
	bh.energy = -300
	lineup := []onCourt{bh, mate(slotC, 5, bundle.Player{NonMatchedTerm: 1.0})}
	acc, _, _ := matchupQualityParts(bh, slotPG, lineup, [6]float64{}, 0)
	if math.Abs(acc-0.9) > 1e-12 {
		t.Errorf("acc = %v, want 0.9", acc)
	}
}

// --- Phase 4: CEngine+0x33F0 usage-dominance accumulator ---------------------
//
// Shared fixture: bh slotSF FGP=60 Stamina=90 → normalized=2.1, fatigue=1.0.
// Pass target at slotC: DefAST48=8.0, league[slotC]=5.0 → matched arm 2.4.
// Non-matched: PG=1.0, SG=2.0, PF=−1.0 → 2.0 (the bh's own 0.5 is skipped).
// acc (Phase 3) = 4.4; phase3-only result = (4.4 + 0 − 2.1)·0.2 = 0.46.

func phase4Fixture() (bh onCourt, lineup []onCourt, league [6]float64) {
	bh = mate(slotSF, 3, bundle.Player{FGP: 60, Stamina: 90, NonMatchedTerm: 0.5})
	lineup = []onCourt{
		mate(slotPG, 1, bundle.Player{NonMatchedTerm: 1.0, Stamina: 50}),
		mate(slotSG, 2, bundle.Player{NonMatchedTerm: 2.0, Stamina: 50}),
		bh,
		mate(slotPF, 4, bundle.Player{NonMatchedTerm: -1.0, Stamina: 50}),
		mate(slotC, 5, bundle.Player{DefAST48: 8.0, NonMatchedTerm: 3.0, Stamina: 50}), // MATCHED
	}
	league[slotC] = 5.0
	return
}

// TestMatchupQualityPhase4_RawAdd: phase4 is added raw, before the ×0.2.
// (4.4 + 3.0 − 2.1)·0.2 = 1.06; phase4 = 0 gives 0.46.
func TestMatchupQualityPhase4_RawAdd(t *testing.T) {
	bh, lineup, league := phase4Fixture()
	if got := matchupQuality(bh, slotC, lineup, league, 0); math.Abs(got-0.46) > 1e-9 {
		t.Errorf("phase4 0: got %v, want 0.46", got)
	}
	if got := matchupQuality(bh, slotC, lineup, league, 3.0); math.Abs(got-1.06) > 1e-9 {
		t.Errorf("phase4 3.0: got %v, want 1.06", got)
	}
}

// phase4Terms gives the slots-1..5 team terms 1..5 by position and the
// slots-6..10 team terms 10, −20, 30, 40, 50.
func phase4Terms() [2][6]float64 {
	return [2][6]float64{
		{0, 1, 2, 3, 4, 5},
		{0, 10, -20, 30, 40, 50},
	}
}

// TestUsageDominanceAdjust_BHFlagGate: when the ball handler's own slot is
// flagged, oo, do and po drop by 2 and the accumulator stays 0. Each other
// flagged slot on his team then adds 1 back. Flags on the other team count for
// nothing.
func TestUsageDominanceAdjust_BHFlagGate(t *testing.T) {
	var flags [ballHandlerFlagCount]int
	flags[3] = ballHandlerFlagValue // the ball handler
	flags[5] = ballHandlerFlagValue // a teammate
	flags[7] = ballHandlerFlagValue // the other team
	acc, oo, do, po := usageDominanceAdjust(3, flags, phase4Terms(), 10, 20, 30)
	if acc != 0 || oo != 9 || do != 19 || po != 29 {
		t.Errorf("got acc %v oo/do/po %d/%d/%d, want 0 9/19/29", acc, oo, do, po)
	}
}

// TestUsageDominanceAdjust_OpponentTerms: with the ball handler's own flag
// clear, each flagged position on his team adds the opposing player's term at
// that position when it is above 0, and adds 1 to oo, do and po.
// Flagged slots 1, 2, 4 → opposing terms 10, −20 (dropped), 40 → acc 50.
func TestUsageDominanceAdjust_OpponentTerms(t *testing.T) {
	var flags [ballHandlerFlagCount]int
	flags[1] = ballHandlerFlagValue
	flags[2] = ballHandlerFlagValue
	flags[4] = ballHandlerFlagValue
	acc, oo, do, po := usageDominanceAdjust(3, flags, phase4Terms(), 10, 20, 30)
	if acc != 50 || oo != 13 || do != 23 || po != 33 {
		t.Errorf("got acc %v oo/do/po %d/%d/%d, want 50 13/23/33", acc, oo, do, po)
	}
}

// TestUsageDominanceAdjust_SecondTeam: a ball handler in slots 6..10 reads his
// team's flags at slots 6..10 and the slots-1..5 team's terms.
// Flagged slots 7 and 10 → terms 2 and 5 → acc 7; oo/do/po +2.
func TestUsageDominanceAdjust_SecondTeam(t *testing.T) {
	var flags [ballHandlerFlagCount]int
	flags[2] = ballHandlerFlagValue // the other team: ignored
	flags[7] = ballHandlerFlagValue
	flags[10] = ballHandlerFlagValue
	acc, oo, do, po := usageDominanceAdjust(8, flags, phase4Terms(), 1, 2, 3)
	if acc != 7 || oo != 3 || do != 4 || po != 5 {
		t.Errorf("got acc %v oo/do/po %d/%d/%d, want 7 3/4/5", acc, oo, do, po)
	}
}

// TestMatchupQualityPassSlotFloor pins the no-pass floor: a pass target of 0
// matches the slot-1 player, the same result as passing slot 1.
func TestMatchupQualityPassSlotFloor(t *testing.T) {
	bh := mate(slotSF, 3, bundle.Player{FGP: 50, Stamina: 50, NonMatchedTerm: 2.0})
	lineup := []onCourt{
		mate(slotPG, 1, bundle.Player{DefAST48: 8.0, NonMatchedTerm: 1.0, Stamina: 50}),
		bh,
	}
	league := [6]float64{}
	got := matchupQuality(bh, 0, lineup, league, 0)
	if want := matchupQuality(bh, slotPG, lineup, league, 0); got != want {
		t.Errorf("passSlot 0 gives %v, passSlot 1 gives %v; want equal", got, want)
	}
	// matched PG = 8.0·0.8 = 6.4, the bh is skipped; (6.4 − 0.1)·0.2 = 1.26
	if math.Abs(got-1.26) > 1e-9 {
		t.Errorf("matchupQuality(passSlot 0) = %v, want 1.26", got)
	}
}
