package backup

import (
	"math"
	"os"
	"testing"
)

// TestTipoffEnergy_PL0014Fixture reads the 10 pl-0014 tip-off players from the
// day-1 .plr (record 0 plus records 393..552, testdata/pl0014_tipoff_plr.bin)
// through ReadPlr and toBundlePlayer and checks each Stamina against the +0xDFC
// value the JSB capture recorded at tip-off.
func TestTipoffEnergy_PL0014Fixture(t *testing.T) {
	f, err := os.Open("testdata/pl0014_tipoff_plr.bin")
	if err != nil {
		t.Fatalf("open fixture: %v", err)
	}
	defer func() { _ = f.Close() }()
	players, err := ReadPlr(f)
	if err != nil {
		t.Fatalf("ReadPlr: %v", err)
	}
	nm := computeLeagueNonMatchedParams(players, nil)
	want := map[int]int{393: 614, 394: 480, 402: 487, 396: 636, 398: 530, 542: 593, 541: 530, 543: 572, 547: 593, 552: 480}
	seen := map[int]bool{}
	for _, p := range players {
		w, ok := want[p.Ordinal]
		if !ok {
			continue
		}
		seen[p.Ordinal] = true
		if got := toBundlePlayer(p, PlbSlot{}, 0, nm).Stamina; got != w {
			t.Errorf("ordinal %d (%s, GP %d, MIN %d): Stamina = %d, want %d",
				p.Ordinal, p.Name, p.RealLifeGP, p.RealLifeMIN, got, w)
		}
	}
	if len(seen) != len(want) {
		t.Fatalf("fixture yielded %d of %d pl-0014 players: %v", len(seen), len(want), seen)
	}
}

// TestTipoffEnergy_NonIntegerMPGTruncates: MPG 70/3 = 23.33 gives 494.67, which
// JSB truncates to 494 (rounding would give 495).
func TestTipoffEnergy_NonIntegerMPGTruncates(t *testing.T) {
	if got := tipoffEnergy(3, 70); got != 494 {
		t.Errorf("tipoffEnergy(3, 70) = %d, want 494", got)
	}
}

// TestTipoffEnergy_ZeroGPReturnsZero: an empty slot (GP 0, MIN field 1) yields
// 0, and a negative GP takes the same early return before any division.
func TestTipoffEnergy_ZeroGPReturnsZero(t *testing.T) {
	if got := tipoffEnergy(0, 1); got != 0 {
		t.Errorf("tipoffEnergy(0, 1) = %d, want 0", got)
	}
	if got := tipoffEnergy(-1, 100); got != 0 {
		t.Errorf("tipoffEnergy(-1, 100) = %d, want 0", got)
	}
}

// TestTipoffEnergy_FloorAt480: zero minutes and MPG 16 (product 339.2) both
// floor at 480.
func TestTipoffEnergy_FloorAt480(t *testing.T) {
	if got := tipoffEnergy(10, 0); got != 480 {
		t.Errorf("tipoffEnergy(10, 0) = %d, want 480", got)
	}
	if got := tipoffEnergy(82, 1312); got != 480 {
		t.Errorf("tipoffEnergy(82, 1312) = %d, want 480", got)
	}
}

// TestTipoffEnergy_CoachingFactor: with the default coaching X = 3 the per-MPG
// factor is 21.2, so MPG 30 gives 636.
func TestTipoffEnergy_CoachingFactor(t *testing.T) {
	factor := tipoffEnergyPerMPG * (1.0 + tipoffCoachingStep*float64(defaultCoachingX))
	if math.Abs(factor-21.2) >= 1e-9 {
		t.Errorf("coaching factor = %v, want 21.2", factor)
	}
	if got := tipoffEnergy(10, 300); got != 636 {
		t.Errorf("tipoffEnergy(10, 300) = %d, want 636", got)
	}
}
