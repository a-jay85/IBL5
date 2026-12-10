package sim

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// --- matrix #15: shot_value assembly + clutch + fatigue --------------------

func TestShotValue_Assembly(t *testing.T) {
	// 2pt normal (fallback path: D60==0 → base2ptFallback): the whole-point
	// v = int(net×500/baseline + base), then int(v×0.001×1000) with no block or
	// flow term.
	net, baseline, base := 2.0, float64(leagueBaselineFallback), base2ptFallback(50)
	v2 := int(net*0.5/baseline*1000 + base)
	want2 := float64(int(float64(v2) * 0.001 * 1000))
	if got := shotValue2pt(onCourt{Player: bundle.Player{FGP: 50}}, twoPtValueInputs{net: 2.0, baseline: leagueBaselineFallback}); got != want2 {
		t.Errorf("2pt = %v, want %v", got, want2)
	}
	// The home shift adds whole points to v before the truncation to 2P‰.
	wantHome := float64(int(float64(v2+5) * 0.001 * 1000))
	if got := shotValue2pt(onCourt{Player: bundle.Player{FGP: 50}}, twoPtValueInputs{net: 2.0, homeShift: 5, baseline: leagueBaselineFallback}); got != wantHome {
		t.Errorf("2pt home = %v, want %v", got, wantHome)
	}
	// 2pt putback (fallback path: D60==0 → base2ptFallback): FGP × fgpToPermille ×
	// 4/3, truncated; the net and the home shift do not enter.
	vPB := int(base * shotClock2ptMult)
	wantPB := float64(int(float64(vPB) * 0.001 * 1000))
	if got := shotValue2pt(onCourt{Player: bundle.Player{FGP: 50}}, twoPtValueInputs{net: 999.0, homeShift: 5, putback: true, baseline: leagueBaselineFallback}); got != wantPB {
		t.Errorf("2pt putback = %v, want %v", got, wantPB)
	}
	// 3pt: int(net×500/(baseline×1.5) + d80) plus the home shift, truncated to
	// 3P‰ (leagueBlk48=defBlkSum=0, so no block term).
	v3 := int(net*0.5/(baseline*threePtBaselineMult)*1000+375) - 5
	want3 := float64(int(float64(v3) * 0.001 * 1000))
	if got := shotValue3pt(2.0, 375, -5, leagueBaselineFallback, 0, 0); got != want3 {
		t.Errorf("3pt = %v, want %v", got, want3)
	}
	// FT without the season block: FTP × 10
	p := onCourt{Player: bundle.Player{FTP: 75}}
	if got := shotValueFT(p); math.Abs(got-750) > 1e-9 {
		t.Errorf("FT = %v, want 750", got)
	}
	// FT with the block: +0xD68, and a 0 there stays 0.
	p.Composites, p.D68 = true, 878
	if got := shotValueFT(p); got != 878 {
		t.Errorf("FT with block = %v, want 878", got)
	}
	p.D68 = 0
	if got := shotValueFT(p); got != 0 {
		t.Errorf("FT with block and D68 0 = %v, want 0", got)
	}
	// Clutch multiplier: rating 5 → 1.03.
	if got := clutchMultiplier(5); math.Abs(got-1.03) > 1e-9 {
		t.Errorf("clutchMult(5) = %v, want 1.03", got)
	}
}

// --- ADR-0045 matrix #6: 2pt make-value calibration ------------------------

// The 2pt make-value is calibrated (fgpToPermille=10.7, leagueBaseline=248) so an
// average shooter's neutral-net value lands near 498‰ (≈49.8% 2pt, the .sco level),
// while the 3pt channel — independent of net and of fgpToPermille — is untouched.
func TestShotValue2pt_Calibration(t *testing.T) {
	// Formula: base2ptFallback = FGP × fgpToPermille (per-mille).
	if got := base2ptFallback(50); got != 50*fgpToPermille {
		t.Errorf("base2ptFallback(50) = %v, want %v", got, 50*fgpToPermille)
	}
	// The archive proves the in-game 2pt% lands ≈50% (matrix #9). Here we assert the
	// make-value for an average shooter (FGP 47, D60==0 → base2ptFallback fallback) with a small positive net
	// sits in a realistic ~44–56% band — neither degenerate-low (the pre-0045 underfit) nor
	// absurd-high.
	if v := shotValue2pt(onCourt{Player: bundle.Player{FGP: 47}}, twoPtValueInputs{net: 5, baseline: leagueBaselineFallback}); v < 440 || v > 560 {
		t.Errorf("avg-FGP 2pt make-value = %.1f‰, want a realistic ~44–56%% band", v)
	}
	// Boundary FGP=0 → base2ptFallback 0; a neutral-net value stays ≥ 0 (no underflow).
	if got := base2ptFallback(0); got != 0 {
		t.Errorf("base2ptFallback(0) = %v, want 0", got)
	}
	if v := shotValue2pt(onCourt{}, twoPtValueInputs{net: 0, baseline: leagueBaselineFallback}); v < 0 {
		t.Errorf("shotValue2pt(0,0) = %v, want ≥ 0 (no underflow)", v)
	}
	// The 3pt make-value does not depend on fgpToPermille (the 2pt recalibration knob).
	// With d80=375 (= leagueBaselineFallback×1.5), net=0, leagueBlk48=defBlkSum=0:
	// shotValue3pt = float64(d80) + 0 + 0 = 375 = leagueBaselineFallback×1.5.
	if got := shotValue3pt(0, 375, 0, leagueBaselineFallback, 0, 0); got != leagueBaselineFallback*1.5 {
		t.Errorf("3pt value = %v, want %v (independent of fgpToPermille)", got, leagueBaselineFallback*1.5)
	}
}

// --- matrix #16: boundaries — 3pt uses net + d80, rand bounds, clutch gate ---

func TestShotValue3pt_UsesNetAndD80(t *testing.T) {
	// 3pt base is float64(d80); d80=0 → base 0; d80=400 → base 400.
	if got := shotValue3pt(0.0, 0, 0, leagueBaselineFallback, 0, 0); got != 0.0 {
		t.Errorf("3pt with d80=0, net=0 = %v, want 0", got)
	}
	if got := shotValue3pt(0.0, 400, 0, leagueBaselineFallback, 0, 0); got != 400.0 {
		t.Errorf("3pt with d80=400, net=0 = %v, want 400", got)
	}
	// Net advantage moves the value: a positive net adds whole points.
	net, baseline := 2.0, float64(leagueBaselineFallback)
	netTerm := float64(int(net * 0.5 / (baseline * threePtBaselineMult) * 1000))
	if got := shotValue3pt(2.0, 0, 0, leagueBaselineFallback, 0, 0); got != netTerm || netTerm <= 0 {
		t.Errorf("3pt net term = %v, want %v (> 0)", got, netTerm)
	}
	// A defense that blocks less than five league-average blockers raises the value.
	if got := shotValue3pt(0.0, 400, 0, leagueBaselineFallback, 2, 0); got <= 400 {
		t.Errorf("3pt with a weak-blocking defense = %v, want > 400", got)
	}
	// A zero baseline skips the net and block terms.
	if got := shotValue3pt(9.0, 400, 5, 0, 2, 0); got != 405 {
		t.Errorf("3pt with zero baseline = %v, want 405", got)
	}
}

// TestShotBaselineOrFallback pins the guard gameloop.go's gs.shotBaseline =
// b.LeagueShotBaseline depends on: bundle.Bundle.LeagueShotBaseline is now
// assembled at bundle-build time (backup.ToBundle's computeLeagueShotBaseline),
// so a bundle whose builder never wired it (or whose raw .plr population had
// no qualifying records) leaves gameState.shotBaseline at the Go zero value —
// this must degrade to leagueBaselineFallback, never a zero divisor for
// shotValue2pt/3pt.
func TestShotBaselineOrFallback(t *testing.T) {
	var zero gameState
	if got := zero.shotBaselineOrFallback(); got != leagueBaselineFallback {
		t.Errorf("zero-value gameState.shotBaselineOrFallback() = %v, want fallback %v", got, leagueBaselineFallback)
	}
	wired := gameState{shotBaseline: 19.7805}
	if got := wired.shotBaselineOrFallback(); got != 19.7805 {
		t.Errorf("wired gameState.shotBaselineOrFallback() = %v, want 19.7805 (pass-through)", got)
	}
}

func TestRollMake_Bounds(t *testing.T) {
	r := rng.New(1)
	// effective = 1000 ≥ rand_int(1,1000) for every roll → always made.
	for i := 0; i < 2000; i++ {
		if !rollMake(1000, 1.0, r) {
			t.Fatal("shot_value 1000 should always make (roll ≤ 1000)")
		}
	}
	// effective = 0.5 < 1 ≤ rand → never made.
	for i := 0; i < 2000; i++ {
		if rollMake(0.5, 1.0, r) {
			t.Fatal("shot_value 0.5 should never make")
		}
	}
}

func TestApplyClutch_Gate(t *testing.T) {
	const sv = 100.0
	// In the window (Q4+, |diff| < 6): scaled by 1.03.
	if got := applyClutch(sv, 5, 4, 0); math.Abs(got-103) > 1e-9 {
		t.Errorf("Q4 diff 0 = %v, want 103", got)
	}
	if got := applyClutch(sv, 5, 5, 5); math.Abs(got-103) > 1e-9 {
		t.Errorf("OT diff 5 = %v, want 103", got)
	}
	// Outside the window: unchanged.
	if got := applyClutch(sv, 5, 3, 0); got != sv {
		t.Errorf("pre-Q4 = %v, want %v (no clutch)", got, sv)
	}
	if got := applyClutch(sv, 5, 4, 6); got != sv {
		t.Errorf("diff 6 = %v, want %v (not < 6)", got, sv)
	}
}

// TestComputeD64BasePrefersBundleValue pins that a bundle's D64 (JSB's
// +0xD64, built by backup firstPass) is the 2pt base, and that a zero D64
// falls back to the shot-time stand-in.
func TestComputeD64BasePrefersBundleValue(t *testing.T) {
	p := bundle.Player{FGP: 50, D60: 620, RealLifeMIN: 1998, RealLifeFGA: 1637, RealLife3GA: 372, RealLifeFTA: 596, RealLifeORB: 233}
	standIn := computeD64Base(onCourt{Player: p})
	if standIn <= 0 {
		t.Fatalf("stand-in base = %v, want > 0", standIn)
	}
	p.D64 = 609
	if got := computeD64Base(onCourt{Player: p}); got != 609 {
		t.Fatalf("bundle D64 609: base = %v, want 609", got)
	}
	p.D64 = -3
	if got := computeD64Base(onCourt{Player: p}); got != -3 {
		t.Fatalf("bundle D64 -3: base = %v, want -3", got)
	}
}

// TestShotDecision_WindowPastRow: a huge shot rate asks for a window wider than
// the 100-bucket row. The window stops at the row's end.
func TestShotDecision_WindowPastRow(t *testing.T) {
	var row shotVarietyRow
	r := rng.New(1)
	for range 250 {
		shotDecision(500, 80, 1, 0, &row, r)
	}
	used := 0
	for _, b := range row {
		used += int(b)
	}
	if used != 50 {
		t.Errorf("after 250 rolls %d buckets are used, want 50 (two full rows, then half of one)", used)
	}
}
