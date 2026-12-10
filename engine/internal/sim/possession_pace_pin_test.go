package sim

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// This file characterizes the SHIPPED pace/possession-count behavior.
//
//	Pin A (TestPossessionStepDistributionPin_Current) — the UNIT step
//	  distribution of possessionTime() at the shipped baseTimeMid center.
//	    Since the pl-0019 base-time port the center is the 13.0 clamp floor
//	    that captures pl-0018 and pl-0019 store on every call; the function
//	    below states the 13.0 geometry. The history that follows is kept.
//	    J24 Phase 2 retired the deterministic round-half-up(base_time) mapping
//	    (FUN_004e4150's composite ratio is dead code — tempo.go const block,
//	    J24 Phase 0/1) in favor of a PER-POSSESSION jittered draw off the
//	    constant base_time: round-half-up(pt/2 + U[0,pt)), with a single
//	    {3..23} redraw on the rare trunc(pt) hit (FUN_004e42e0 half-court step
//	    class, code 6). Pin A now locks that jittered draw's geometry at the
//	    FAITHFUL baseTimeMid = 16.0 center (J25 walkback from the provisional
//	    17.7 — tempo.go const block): sample mean ~15.81, support [3,24], the
//	    pre-redraw floor at bucket 8, and the redraw-drained trunc(pt)=16
//	    bucket. It supersedes the retired four-bucket (13/14/15/16,
//	    ~1/6-1/3-1/3-1/6) deterministic-sweep pin.
//
//	Pin B (TestPossessionCountLoopPin_Current) — the full-loop per-team
//	  possession COUNT over richBundle. This is a characterization + permanent
//	  invariants, NOT a step-rule tripwire, and deliberately so:
//	    base_time is CONSTANT (J24 Phase 1: 5.60's composite ratio is dead
//	    code — tempo.go const block); the jittered PER-POSSESSION step (J24
//	    Phase 2) means possession count can now vary slightly team-to-team and
//	    seed-to-seed (unlike the fully-deterministic pre-Phase-2 shared step),
//	    but the mean stays close to the retired deterministic-step center. The
//	    real cross-team Var(lnPOSS) gate lives in the archive test
//	    TestRealArchive_PossessionCoupling (internal/calibrate), which
//	    measures it on the multi-team corpus. So Pin B locks the loop-level
//	    count characterization (mean ~120/team at the 13.0 center) plus the
//	    permanent sanity invariants.
//
// See plan jsb-j21-pace-dispersion-fidelity.md Phase 1 (characterization pins),
// ADR-0085 (the round-vs-truncate fidelity finding), and the J24 Phase 2 port
// (FUN_004e42e0 half-court jitter) for the mechanics these pins record.

func TestPossessionStepDistributionPin_Current(t *testing.T) {
	r := rng.New(1)
	const n = 100000
	counts := map[int]int{}
	var sum float64
	for i := 0; i < n; i++ {
		step := possessionTime(baseTimeMid, r)
		counts[step]++
		sum += float64(step)
	}
	mean := sum / n

	// PIN: the observed sample mean at seed=1, n=100000. At pt=13.0 the
	// pre-redraw step round-half-up(6.5 + U[0,13)) is uniform on {7..19}, mean
	// 13. The redraw replaces every trunc(pt)=13 hit with rand_int(21)+3, which
	// is uniform on {4..24}, mean 14, so the analytic mean is 13 + 1/13 =
	// 13.0769. Re-baselined for the pl-0019 base-time port (16.0 -> 13.0):
	// 15.8072 -> 13.0770, measured directly. Re-baseline again if a later
	// tempo-step change moves the observed mean outside the band.
	const center = 13.0770
	const band = 0.15
	if math.Abs(mean-center) > band {
		t.Errorf("jittered step mean drifted: got %.4f, want %.2f ± %.2f", mean, center, band)
	}
	// Permanent invariant: support is [4,24]. The pre-redraw step spans {7..19};
	// the redraw spans {4..24}, so both bounds come from the redraw.
	for step := range counts {
		if step < 4 || step > 24 {
			t.Errorf("possessionTime returned step %d outside support [4,24]", step)
		}
	}
	// Permanent invariant: every pre-redraw bucket {7..19} except the
	// redraw-drained trunc(pt)=13 bucket carries real mass. pt/2 is a
	// half-integer, so every bucket covers a full unit of the jitter and none is
	// a thin edge bucket.
	var interiorSum, interiorN float64
	for step := 7; step <= 19; step++ {
		if step == 13 {
			continue
		}
		if counts[step] == 0 {
			t.Errorf("bucket %d carries no mass across %d draws", step, n)
		}
		interiorSum += float64(counts[step])
		interiorN++
	}
	// Permanent invariant: the trunc(pt)=13 bucket is DRAINED, not empty. Every
	// pre-redraw 13 is redrawn into {4..24}, so bucket 13 keeps only the
	// redraw's own 1/21 share of that mass, an order of magnitude below its
	// neighbours. Stated as a ratio against the interior mean so it is
	// independent of n: if the redraw stops firing, bucket 13 jumps to full
	// height and this trips; if the redraw loops instead of drawing once,
	// bucket 13 empties and the nonzero half trips.
	interiorMean := interiorSum / interiorN
	if counts[13] == 0 {
		t.Errorf("trunc(pt)=13 bucket is empty across %d draws — the single {4..24} redraw should still land back on 13 ~1/21 of the time", n)
	}
	if float64(counts[13]) > interiorMean/5.0 {
		t.Errorf("trunc(pt)=13 bucket not drained: got %d, want <= %.0f (interior mean %.0f / 5) — the redraw may not be firing",
			counts[13], interiorMean/5.0, interiorMean)
	}
	// Permanent invariant: redraw evidence. Steps outside the pre-redraw range
	// {7..19} can only come from the redraw, so both sides must appear.
	sawBelow, sawAbove := false, false
	for step := 4; step < 7; step++ {
		sawBelow = sawBelow || counts[step] > 0
	}
	for step := 20; step <= 24; step++ {
		sawAbove = sawAbove || counts[step] > 0
	}
	if !sawBelow || !sawAbove {
		t.Errorf("no redraw-only step observed across %d draws (below 7: %v, above 19: %v) — redraw may not be firing", n, sawBelow, sawAbove)
	}
}

func TestPossessionCountLoopPin_Current(t *testing.T) {
	b := richBundle()
	// Per-team possession counts across the seed sweep (one count per team per game).
	var perTeam []int
	for seed := uint64(1); seed <= 40; seed++ {
		g := Simulate(b, seed).Games[0]
		byTeam := map[int]int{}
		periods := 0
		for _, e := range g.Events {
			if e.Kind == result.EventPossessionStart {
				byTeam[e.TeamID]++
			}
			periods = max(periods, e.Period)
		}
		if len(byTeam) != 2 {
			t.Fatalf("seed %d: expected 2 teams with possessions, got %d: %v", seed, len(byTeam), byTeam)
		}
		// Permanent invariant: both teams must run possessions, and neither may
		// dominate the other implausibly. Pre-Phase-2 this held under strict
		// equality (shared deterministic step kept both teams' counts equal);
		// the J24 Phase 2 per-possession jitter can now split a trailing
		// half-possession between teams, so the ratio bound (not exact
		// equality) is what's permanent.
		var lo, hi, total int
		first := true
		for _, c := range byTeam {
			if c <= 0 {
				t.Errorf("seed %d: a team ran 0 possessions: %v", seed, byTeam)
			}
			if first || c < lo {
				lo = c
			}
			if first || c > hi {
				hi = c
			}
			first = false
			total += c
			perTeam = append(perTeam, c)
		}
		if lo > 0 && float64(hi)/float64(lo) > 1.25 {
			t.Errorf("seed %d: per-team possession ratio implausible: %v", seed, byTeam)
		}
		// Permanent invariant: total possessions per game in an NBA-plausible
		// band. RE-BASELINED for J24 §1d steal-gating partition: steal-armed
		// gate-FAIL possessions (≈65% of steal-followed possessions) switch from
		// r.IntN(3) ∈ {0,1,2}s (mean 1s) to possessionTime() ∈ [3,27]s (mean
		// ~17.46s), a much longer drain that reduces total possessions per game.
		// Measured directly (seeds 1-40, richBundle) at the J25 faithful
		// baseTimeMid=16.0: total possessions/game ranged [202,243], comfortably
		// inside the band. The [160,300] bounds are UNCHANGED across the J25
		// walkback — they are a permanent NBA-plausibility gate, not a
		// characterization, so they were re-confirmed rather than re-baselined.
		// (At the retired 17.7 center the same sweep measured [178,218].)
		// The band is per 48 minutes, so an overtime game's count is scaled
		// to regulation length: seed 12 runs three overtimes and 326
		// possessions, 248 per 48 minutes.
		gameSeconds := regulationPeriods*quarterSeconds + max(periods-regulationPeriods, 0)*otSeconds
		per48 := total * regulationPeriods * quarterSeconds / gameSeconds
		if per48 < 160 || per48 > 300 {
			t.Errorf("seed %d: %d possessions per 48 minutes (%d over %d periods) outside plausible [160,300]", seed, per48, total, periods)
		}
	}

	if len(perTeam) == 0 {
		t.Fatalf("no possession_start events observed across the sweep")
	}
	var mean float64
	for _, c := range perTeam {
		mean += float64(c)
	}
	mean /= float64(len(perTeam))

	// PIN: characterization of the current loop-level per-team possession count.
	// This is NOT a step-rule tripwire — re-baseline if a change intentionally
	// moves the loop-level count on this fixture.
	//
	// Re-baselined for J24 Phase 3 steal-transition step class: 107.0 -> 122.5.
	// gameloop.go now routes a possession's step draw off the PRIOR
	// possession's outcome (possOutcome, possession.go): following a steal
	// (possSteal) the step is r.IntN(3) ∈ {0,1,2}s (mean 1s) instead of the
	// half-court jittered possessionTime() draw (mean ~13.65s at baseTimeMid,
	// the then-shipped center). Steal-driven turnovers are the dominant
	// turnover source (ADR-0045), so a meaningful share of possessions now draw
	// the fast class, pulling the per-game mean step down and possession count
	// up substantially — measured directly at seed=1..40 on richBundle:
	// 122.4500 (matches a 200-seed sweep of the same fixture at 123.1000
	// within noise, ad hoc verification, not part of this pin).
	//
	// Re-baselined AGAIN for J24 Phase 4 DRB-push step class: 122.5 -> 138.3.
	// A possession following a DRB-ending possession (possDRB) now ALSO draws a
	// fast step (r.IntN(3)+2 ∈ {2,3,4}s, mean 3s) whenever the shared opening
	// roll passes (gs.drbPushFired, captured once in possession.go's fbPending
	// branch — see transition.go's transitionOpening docblock), instead of
	// falling through to the half-court jittered draw unconditionally. Since a
	// defensive rebound is a common non-scoring ending, a further share of
	// possessions now draw a fast step, pulling the mean step down and
	// possession count up again — measured directly at seed=1..40 on
	// richBundle: 138.3375. The total-possessions-per-game invariant above was
	// unaffected at that center: measured range over the same sweep was
	// [255,319], well inside the then-shipped [150,340].
	//
	// Re-baselined AGAIN for the J24 Phase 5 NO-GO tempo.go re-center
	// (baseTimeMid 13.65 -> 17.7): 138.3 -> 109.4. The slower half-court
	// jittered step (mean ~17.46s vs ~13.63s, Pin A) is the DOMINANT step class
	// (the fast steal/DRB-push classes only fire on the possession FOLLOWING
	// those outcomes, not every possession), so slowing it down pulls the
	// per-team count back down substantially even though the fast classes are
	// unchanged — measured directly at seed=1..40 on richBundle: 109.3750.
	//
	// Re-baselined AGAIN for J24 mix-fixes-2 steal split + nonStealTurnover:
	// 109.4 -> 104.4625. nonStealTurnover draws an unconditional Float64 per
	// possession, shifting the RNG stream and altering subsequent step draws.
	// Measured directly at seed=1..40 on richBundle: 104.4625.
	//
	// Re-baselined AGAIN for J24 §1d steal-gating partition: 104.4625 -> 97.9000.
	// Steal-armed gate-FAIL possessions (≈65% of steal-followed) switch from
	// r.IntN(3) ∈ {0,1,2}s (mean 1s) to possessionTime() ∈ [3,27]s (mean ~17.46s).
	// Gate-pass steal possessions keep r.IntN(3)+2 ∈ {2,3,4}s (mean 3s, same draw
	// count as before). Since steals are a common turnover source (ADR-0045), the
	// gate-fail path's longer draw pulls mean step UP and possession count DOWN
	// substantially — measured directly at seed=1..40 on richBundle: 97.9000.
	//
	// Re-baselined AGAIN for the J25 faithful walkback (tempo.go baseTimeMid
	// 17.7 -> 16.0): 97.9000 -> 109.0000. The half-court jittered step is the
	// dominant class, so speeding it up (Pin A mean 17.46 -> 15.81, a 1.104×
	// ratio) raises the per-team count; the observed 97.90 -> 109.00 is 1.113×,
	// slightly above the step-mean ratio because the unchanged fast classes
	// occupy a marginally smaller share of a longer possession list. Measured
	// directly at seed=1..40 on richBundle: 109.0000.
	//
	// Re-baselined AGAIN for the pl-0033 made-shot text draw: 109.0000 ->
	// 105.7000. Later draw-order ports had already moved the measured mean to
	// 107.0000 inside the band. The text draw adds one raw draw after each
	// made-2 and-one, which shifts every later draw in the game; no step rule
	// changed. Measured directly at seed=1..40 on richBundle: 105.7000.
	//
	// Re-baselined AGAIN for the pl-0037 rebound routine port: 105.7000 ->
	// 101.8375. A kept offensive board now runs its own 1 to 3 second clock
	// step mid-trip, so each period holds fewer possessions. Measured directly
	// at seed=1..40 on richBundle: 101.8375.
	//
	// Re-baselined AGAIN for the pl-0019 base-time port (tempo.go baseTimeMid
	// 16.0 -> 13.0, the clamp floor every pl-0018 and pl-0019 capture record
	// stores): 101.8375 -> 120.7125. The half-court step is the dominant class,
	// and its mean falls from 15.81 to 13.08 (Pin A). Measured directly at
	// seed=1..40 on richBundle: 120.7125.
	const (
		center = 120.7125
		band   = 3.0
	)
	if math.Abs(mean-center) > band {
		t.Errorf("mean per-team possessions/game drifted: got %.4f, want %.1f ± %.1f", mean, center, band)
	}
}
