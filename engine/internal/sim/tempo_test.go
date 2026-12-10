package sim

import (
	"math"
	"reflect"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// The roster-dependent teamBaseTime tests retired with the additive stand-in
// (J24 Phase 0/1). These tests lock the possession-step mapping and, below it,
// each game's base time (gameBaseTime). options_test.go covers the constant a
// bundle without base-time inputs gets (resolveBaseTimeMid).
//
// J24 Phase 2 retired the DETERMINISTIC round-half-up(pt) mapping in favor of a
// per-possession jittered draw (FUN_004e42e0 half-court step class — see
// possessionTime's docblock in tempo.go). The jitter is the first stochastic
// clock mechanic this engine ports; TestPossessionTime_FallbackBounds below
// only locks the surviving deterministic parts (the pt derivation + the [1,24]
// out-of-range fallback), and the new distribution tests lock the stochastic
// jitter/redraw behavior statistically.

// TestPossessionTime_FallbackBounds locks the (2.0−factor) pt form and the
// 24.0 out-of-range fallback that feed the jittered draw — deterministic
// upstream of the RNG. It does not (and cannot) pin an exact step: it fixes
// the RNG draw to 0.0 (r.Float64() returns a deterministic value, but this
// test only needs the pt derivation, not a specific jittered outcome) by
// checking pt indirectly through the returned step's plausible bounds.
func TestPossessionTime_FallbackBounds(t *testing.T) {
	r := rng.New(1)
	// In-range base_time: pt = 14.0, so step = round-half-up(7.0 + U[0,14)),
	// landing in [7,21] pre-redraw. The redraw only fires on the pt==14 exact
	// hit; rand_int(21)+3 lands in {4..24} because rand_int returns 1..bound.
	if got := possessionTime(14.0, r); got < 4 || got > 24 {
		t.Fatalf("in-range possessionTime(14.0, r) = %d, want in [4,24]", got)
	}
	// Over-range base_time resets pt to the JSB fallback of 24: step =
	// round-half-up(12.0 + U[0,24)), landing in [12,36] pre-redraw (redraw
	// widens the floor to 4 on the pt==24 exact hit).
	if got := possessionTime(25.0, r); got < 4 || got > 36 {
		t.Fatalf("over-range possessionTime(25.0, r) = %d, want in [4,36]", got)
	}
	// Under-range base_time likewise resets pt to 24.
	if got := possessionTime(0.5, r); got < 4 || got > 36 {
		t.Fatalf("under-range possessionTime(0.5, r) = %d, want in [4,36]", got)
	}
}

// TestPossessionTime_JitterMeanPreservation locks the jittered draw's central
// tendency: round-half-up(pt/2 + U[0,pt)) has expectation pt (U[0,pt)'s mean is
// pt/2, so pt/2 + pt/2 = pt), and the rare {3..23} redraw on the trunc(pt) hit
// does not materially move that mean at 100000+ draws. baseTime=13.65 is a
// representative in-range base_time (the pre-J24-Phase-5 center) — not the
// shipped baseTimeMid (16.0, tempo.go, J25 faithful walkback); the shipped center's mean is separately
// pinned by TestPossessionStepDistributionPin_Current (possession_pace_pin_test.go).
func TestPossessionTime_JitterMeanPreservation(t *testing.T) {
	r := rng.New(1)
	const n = 100000
	const baseTime = 13.65
	var sum float64
	for i := 0; i < n; i++ {
		sum += float64(possessionTime(baseTime, r))
	}
	mean := sum / n
	if math.Abs(mean-baseTime) > 0.5 {
		t.Errorf("jittered step mean = %.4f, want %.2f ± 0.5", mean, baseTime)
	}
}

// TestPossessionTime_JitterSupportAndRedraw locks the support of the jittered
// draw at baseTime=13.65 (pt=13.65, so the pre-redraw step is
// round-half-up(6.825 + U[0,13.65)) ∈ {7..20}, and the trunc(pt)=13 hit
// redraws into {3..23}) and confirms the redraw branch actually fires: both a
// value below the pre-redraw floor of 7 (only reachable via redraw) and a
// value in the ordinary {7..20} range must appear in the sample.
func TestPossessionTime_JitterSupportAndRedraw(t *testing.T) {
	r := rng.New(2)
	const n = 100000
	const baseTime = 13.65
	sawBelowFloor := false // only reachable via the {4..24} redraw
	sawOrdinary := false
	for i := 0; i < n; i++ {
		step := possessionTime(baseTime, r)
		if step < 4 || step > 24 {
			t.Fatalf("possessionTime(%.2f, r) = %d, want in [4,24]", baseTime, step)
		}
		if step < 7 {
			sawBelowFloor = true
		}
		if step >= 7 && step <= 20 {
			sawOrdinary = true
		}
	}
	if !sawBelowFloor {
		t.Errorf("never observed a step < 7 across %d draws — redraw branch never fired", n)
	}
	if !sawOrdinary {
		t.Errorf("never observed a step in [7,20] across %d draws", n)
	}
}

// TestPossessionTime_JitterRedrawEvidence locks that the trunc(pt)=13 bucket
// loses mass to the redraw: without a redraw, round-half-up(pt/2 + U[0,pt))
// lands on exactly trunc(pt) for a rounding-bucket share roughly comparable to
// its neighbor 14's share (both interior buckets of a near-uniform jitter).
// Because every trunc(pt) hit gets redrawn away, share(13) must sit well below
// share(14).
func TestPossessionTime_JitterRedrawEvidence(t *testing.T) {
	r := rng.New(3)
	const n = 200000
	const baseTime = 13.65
	counts := map[int]int{}
	for i := 0; i < n; i++ {
		counts[possessionTime(baseTime, r)]++
	}
	share13 := float64(counts[13]) / n
	share14 := float64(counts[14]) / n
	if share13 >= share14-0.02 {
		t.Errorf("redraw evidence missing: share(13) = %.4f, share(14) = %.4f — want share(13) < share(14) - 0.02", share13, share14)
	}
}

// TestPossessionTime_ProgressBoundary locks that possessionTime always
// terminates the gameloop's `for gs.clock > 0` loop: step is always >= 1
// across a spread of base_time values including both in-range and
// out-of-range (fallback-triggering) inputs.
func TestPossessionTime_ProgressBoundary(t *testing.T) {
	r := rng.New(4)
	const n = 10000
	for _, baseTime := range []float64{0.5, 13.0, 13.65, 16.0, 25.0} {
		for i := 0; i < n; i++ {
			step := possessionTime(baseTime, r)
			if step < 1 {
				t.Fatalf("possessionTime(%.2f, r) = %d, want >= 1 (loop progress)", baseTime, step)
			}
			// Out-of-range base_time clamps pt to 24: round-half-up(12 +
			// U[0,24)) ∈ {12..36}, and the trunc(pt)=24 redraw widens the
			// floor to {4..24} — so the full support at the fallback is
			// [4,36].
			if (baseTime == 0.5 || baseTime == 25.0) && step > 36 {
				t.Fatalf("possessionTime(%.2f, r) = %d, want <= 36 at the 24.0 fallback", baseTime, step)
			}
		}
	}
}

// TestPossessionTime_RawDrawShape pins how possessionTime takes its draws in a
// replay. The jitter draw reads Raw() under possessionTime's own frame, which
// DrawSites maps to the rand wrapper JSB's draw log names. At pt=16, raw 16384
// gives 8 + 16384/32768 × 16 = 16, which is trunc(pt), so the redraw fires and
// takes its one raw draw through randInt (rand_int). Raw 0 then gives
// rand_int(21) = 1, so the step is 4.
func TestPossessionTime_RawDrawShape(t *testing.T) {
	r, err := rng.NewReplay([]int{16384, 0})
	if err != nil {
		t.Fatalf("replay: %v", err)
	}
	if got := possessionTime(16.0, r); got != 4 {
		t.Fatalf("possessionTime(16.0) = %d, want 4 (redraw rand_int(21)=1, +3)", got)
	}
	d := r.Draws()
	if len(d) != 2 {
		t.Fatalf("took %d draws, want 2", len(d))
	}
	if d[0].API != "raw" || d[0].Caller != "sim.possessionTime" {
		t.Errorf("draw 0 = %+v, want raw from sim.possessionTime", d[0])
	}
	if d[1].API != "raw" || d[1].Caller != "sim.randInt" {
		t.Errorf("draw 1 = %+v, want raw from sim.randInt", d[1])
	}

	// Raw 2047 gives 8 + 2047/2048 = 8.9995..., whose fraction is at least 0.5,
	// so round-half-up gives 9 and no redraw fires.
	r, err = rng.NewReplay([]int{2047})
	if err != nil {
		t.Fatalf("replay: %v", err)
	}
	if got := possessionTime(16.0, r); got != 9 {
		t.Fatalf("possessionTime(16.0) on raw 2047 = %d, want 9", got)
	}
	if d := r.Draws(); len(d) != 1 || d[0].API != "raw" {
		t.Fatalf("draws %+v, want one raw draw", d)
	}
}

// slowBundle is rotationBundle with the base-time inputs of two slow teams.
func slowBundle() bundle.Bundle {
	b := rotationBundle()
	b.LeagueGameMinutes = 24
	b.LeagueRate48 = &bundle.LeagueRate48{PF: 4, TOV: 3, FTA: 5, FGA: 17, ORB: 2, DRB: 6}
	b.Teams[0].Pace = &bundle.TeamPace{D70: 12, D88: 82, DA8: 15, DB8: 14, DC0: 30, DD0: 8, DD8: 15, GameMinutes: 24}
	b.Teams[1].Pace = &bundle.TeamPace{D70: 13, D88: 70, DA8: 18, DB8: 12, DC0: 31, DD0: 7, DD8: 14, GameMinutes: 30}
	return b
}

// TestGameBaseTime works one game out by hand and hands computeBaseTime the
// same numbers, the visitor as team 1.
func TestGameBaseTime(t *testing.T) {
	b := slowBundle()
	home, visitor := &b.Teams[0], &b.Teams[1]
	// u = (24/24 + 24/30)/2, p2 = 3*4.5 + (4+17)*5, p3 = 2*5.
	want, _ := computeBaseTime((1+0.8)/2, 118.5, 10, 1,
		tempoRates{FTComposite: 13, TwoPA: 70, ThreePA: 18, ORB: 12, DRB: 31, STL44: 7, TVR: 14},
		tempoRates{FTComposite: 12, TwoPA: 82, ThreePA: 15, ORB: 14, DRB: 30, STL44: 8, TVR: 15})
	if want <= baseTimeLow || want >= baseTimeHigh {
		t.Fatalf("fixture's base time %v sits on a clamp", want)
	}
	if got := gameBaseTime(b, visitor, home, Options{}); math.Abs(got-want) > 1e-9 {
		t.Errorf("gameBaseTime = %v, want %v", got, want)
	}
	if got := gameBaseTime(b, visitor, home, Options{BaseTimeMid: ptrF(14.5)}); got != 14.5 {
		t.Errorf("with an override = %v, want 14.5", got)
	}
}

// TestGameBaseTimeMissingInput: without any one input the game runs the constant.
func TestGameBaseTimeMissingInput(t *testing.T) {
	for name, drop := range map[string]func(*bundle.Bundle) (visitor, home *bundle.Team){
		"league minutes": func(b *bundle.Bundle) (_, _ *bundle.Team) { b.LeagueGameMinutes = 0; return &b.Teams[1], &b.Teams[0] },
		"league rates":   func(b *bundle.Bundle) (_, _ *bundle.Team) { b.LeagueRate48 = nil; return &b.Teams[1], &b.Teams[0] },
		"visitor pace":   func(b *bundle.Bundle) (_, _ *bundle.Team) { b.Teams[1].Pace = nil; return &b.Teams[1], &b.Teams[0] },
		"home pace":      func(b *bundle.Bundle) (_, _ *bundle.Team) { b.Teams[0].Pace = nil; return &b.Teams[1], &b.Teams[0] },
		"visitor":        func(b *bundle.Bundle) (_, _ *bundle.Team) { return nil, &b.Teams[0] },
		"home":           func(b *bundle.Bundle) (_, _ *bundle.Team) { return &b.Teams[1], nil },
	} {
		b := slowBundle()
		visitor, home := drop(&b)
		if got := gameBaseTime(b, visitor, home, Options{}); got != baseTimeMid {
			t.Errorf("without %s: %v, want %v", name, got, baseTimeMid)
		}
	}
}

// TestGameBaseTimeLive: a live game runs the base time gameBaseTime gives it.
func TestGameBaseTimeLive(t *testing.T) {
	b := slowBundle()
	run := func(opts Options) result.Result {
		res, err := SimulateWith(b, 7, opts)
		if err != nil {
			t.Fatal(err)
		}
		return res
	}
	live := run(Options{})
	pt := gameBaseTime(b, &b.Teams[1], &b.Teams[0], Options{})
	if !reflect.DeepEqual(live, run(Options{BaseTimeMid: &pt})) {
		t.Errorf("the game does not run at base time %v", pt)
	}
	if reflect.DeepEqual(live, run(Options{BaseTimeMid: ptrF(baseTimeMid)})) {
		t.Error("the game runs at the constant")
	}
}
