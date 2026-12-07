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
	got := matchupQuality(oc(slotPG, bundle.Player{FGP: 50, Stamina: 50}), slotPG, threeDefenders(), [6]float64{}, [6]bool{}, [6]bool{})
	if math.Abs(got-(-0.02)) > 1e-9 {
		t.Errorf("matchupQuality(50) = %v, want -0.02", got)
	}
	// Deterministic: identical inputs reproduce the result exactly.
	if again := matchupQuality(oc(slotPG, bundle.Player{FGP: 50, Stamina: 50}), slotPG, threeDefenders(), [6]float64{}, [6]bool{}, [6]bool{}); again != got {
		t.Errorf("non-deterministic: %v vs %v", got, again)
	}
}

// --- matrix #14: boundary — zero composite defaults to 50; fatigue cap -----

func TestMatchupQuality_Boundaries(t *testing.T) {
	// Zero composite defaults to 50 → same −0.02.
	if got := matchupQuality(oc(slotPG, bundle.Player{FGP: 0, Stamina: 50}), slotPG, threeDefenders(), [6]float64{}, [6]bool{}, [6]bool{}); math.Abs(got-(-0.02)) > 1e-9 {
		t.Errorf("zero composite = %v, want -0.02 (defaults to 50)", got)
	}
	// Fatigue caps at 1.0 even for very high energy — Phase-3 aggregates are 0
	// (fixture carries zero DefAST48/NonMatchedTerm/league array), so the
	// result is unaffected and stays finite.
	if got := matchupQuality(oc(slotPG, bundle.Player{FGP: 99, Stamina: 100000}), slotPG, threeDefenders(), [6]float64{}, [6]bool{}, [6]bool{}); math.IsNaN(got) || math.IsInf(got, 0) {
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
	got := matchupQuality(bh, slotSG, lineup, league, [6]bool{}, [6]bool{})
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
	got := matchupQuality(bh, slotSF, lineup, league, [6]bool{}, [6]bool{})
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
	got := matchupQuality(bh, slotPG, lineup, league, [6]bool{}, [6]bool{})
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
	got := matchupQuality(bh, slotPG, lineup, league, [6]bool{}, [6]bool{})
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
// Shared fixture for Phase-4 tests: bh slotSF FGP=60 Stamina=90 →
//   normalized=2.1, fatigue=1.0
// Pass target at slotC: DefAST48=8.0, league[slotC]=5.0 →
//   matched arm = (8−5)·0.8·1.0 = 2.4
// Non-matched: PG NonMatchedTerm=1.0, SG=2.0, PF=−1.0 →
//   nonMatch = (1+2−1)·1.0 = 2.0 (the bh's own 0.5 is skipped)
// acc (Phase 3) = 2.4 + 2.0 = 4.4
// phase3-only result = (4.4 + 0 − 2.1)·0.2 = 0.46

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

// TestMatchupQualityPhase4_BHFlagGate: when the ball-handler's slot is
// usage-dominant, the Phase-4 gate closes and phase4 == 0.
// acc=4.4, phase4=0 → (4.4+0−2.1)·0.2 = 0.46
func TestMatchupQualityPhase4_BHFlagGate(t *testing.T) {
	bh, lineup, league := phase4Fixture()
	var offFlags, defFlags [6]bool
	offFlags[slotSF] = true // BH slot dominant → gate closed
	for i := 1; i <= 5; i++ {
		defFlags[i] = true // all flagged (gate would fire if open)
	}
	got := matchupQuality(bh, slotC, lineup, league, offFlags, defFlags)
	want := 0.46
	if math.Abs(got-want) > 1e-9 {
		t.Errorf("BH flag gate: got %v, want %v", got, want)
	}
}

// TestMatchupQualityPhase4_DefenderFlagPositive: gate open; PG and SG flagged
// with positive NonMatchedTerm.
// phase4 = 1.0 + 2.0 = 3.0 → (4.4 + 3.0 − 2.1)·0.2 = 1.06
func TestMatchupQualityPhase4_DefenderFlagPositive(t *testing.T) {
	bh, lineup, league := phase4Fixture()
	var offFlags, defFlags [6]bool
	defFlags[slotPG] = true
	defFlags[slotSG] = true
	got := matchupQuality(bh, slotC, lineup, league, offFlags, defFlags)
	want := 1.06
	if math.Abs(got-want) > 1e-9 {
		t.Errorf("positive flags: got %v, want %v", got, want)
	}
}

// TestMatchupQualityPhase4_NegativeExcluded: gate open; only PF flagged with a
// negative NonMatchedTerm=−1.0. Negative terms must NOT accumulate.
// phase4 = 0 → 0.46. If negatives were summed: (4.4−1.0−2.1)·0.2 = 0.26.
func TestMatchupQualityPhase4_NegativeExcluded(t *testing.T) {
	bh, lineup, league := phase4Fixture()
	var offFlags, defFlags [6]bool
	defFlags[slotPF] = true
	got := matchupQuality(bh, slotC, lineup, league, offFlags, defFlags)
	want := 0.46
	if math.Abs(got-want) > 1e-9 {
		t.Errorf("negative excluded: got %v, want %v (wrong: %.2f if negatives summed)", got, want, 0.26)
	}
}

// TestMatchupQualityPhase4_CombinedPhase3And4: gate open; the matched slot C is
// also flagged (NonMatchedTerm=3.0), PG flagged (1.0), PF flagged negative
// (excluded). Phase 3 acc stays 4.4; Phase 4 consumes the matched player's
// NonMatchedTerm even though Phase 3 used his DefAST48.
// phase4 = 3.0 + 1.0 = 4.0 → (4.4 + 4.0 − 2.1)·0.2 = 1.26
func TestMatchupQualityPhase4_CombinedPhase3And4(t *testing.T) {
	bh, lineup, league := phase4Fixture()
	var offFlags, defFlags [6]bool
	defFlags[slotC] = true
	defFlags[slotPG] = true
	defFlags[slotPF] = true
	got := matchupQuality(bh, slotC, lineup, league, offFlags, defFlags)
	want := 1.26
	if math.Abs(got-want) > 1e-9 {
		t.Errorf("combined Phase3+4: got %v, want %v", got, want)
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
	got := matchupQuality(bh, 0, lineup, league, [6]bool{}, [6]bool{})
	if want := matchupQuality(bh, slotPG, lineup, league, [6]bool{}, [6]bool{}); got != want {
		t.Errorf("passSlot 0 gives %v, passSlot 1 gives %v; want equal", got, want)
	}
	// matched PG = 8.0·0.8 = 6.4, the bh is skipped; (6.4 − 0.1)·0.2 = 1.26
	if math.Abs(got-1.26) > 1e-9 {
		t.Errorf("matchupQuality(passSlot 0) = %v, want 1.26", got)
	}
}
