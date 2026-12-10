package sim

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/result"
)

// TestOriginSharePin_Current pins the CURRENT engine's field-goal-attempt
// origin mix (share of total FGA per origin) to a ±0.02 (2 percentage-point)
// band around the values observed on this sweep. This is a characterization
// pin, not a target: it encodes what the engine does today so a future
// restructure of within-possession shot generation shows up as a test
// failure here rather than silently drifting. Band centers were read off a
// throwaway counting run over the same fixture/seed sweep as
// TestShotOrigin_BySite (origin_test.go) — seeds 1..40 against richBundle(),
// counting result.EventShotAttempt events by e.Origin.
func TestOriginSharePin_Current(t *testing.T) {
	b := richBundle()
	counts := map[result.ShotOrigin]int{}
	total := 0
	for seed := uint64(1); seed <= 40; seed++ {
		g := Simulate(b, seed).Games[0]
		for _, e := range g.Events {
			if e.Kind != result.EventShotAttempt {
				continue
			}
			counts[e.Origin]++
			total++
		}
	}

	if total == 0 {
		t.Fatalf("no field-goal-attempt events observed across the sweep")
	}

	initialShare := float64(counts[result.OriginInitial]) / float64(total)
	orebShare := float64(counts[result.OriginOffReb]) / float64(total)
	transitionShare := float64(counts[result.OriginTransition]) / float64(total)

	const band = 0.02

	// PIN: re-baseline if a future within-possession-generation change moves this
	// Re-baselined for J24 Phase 5 steal-split + nonStealTurnover: 0.721140 -> 0.694298.
	// nonStealTurnover fires before the shot path, removing some initial FGA;
	// transition shots are unaffected (runTransitionPossession doesn't call it),
	// so the transition fraction grows relative to total FGA. Measured seed=1..40.
	//
	// Re-baselined 2026-07-23 reverting the 2026-07-22 revert: putback 3pt is
	// suppressed again (faithful JSB 5.60 per ADJUDICATION 2026-07-23). OReb
	// continuations restricted to {2pt, foul} — higher make rate → fewer OReb
	// continuations: oreb 0.165285 -> 0.145612, with initial 0.680608 -> 0.697127
	// and transition 0.154107 -> 0.157261. All three re-measured seed=1..40.
	//
	// Re-baselined 2026-12-02 for the pl-0011 play-outcome selector port: a
	// putback now retries a turnover pick instead of turning the ball over, so
	// more putbacks reach a shot. oreb 0.145612 -> 0.181849, initial 0.697127 ->
	// 0.656520, transition 0.157261 -> 0.161631. All three re-measured seed=1..40.
	//
	// Re-baselined 2026-12-03 for the pl-0037 rebound routine port: an
	// offensive board now keeps the ball only when the rebound-follow roll
	// passes and the retention roll falls under orebProbability, so far fewer
	// trips reach a putback. oreb 0.181849 -> 0.079495, initial 0.656520 ->
	// 0.781120, transition 0.161631 -> 0.139385. All three re-measured seed=1..40.
	//
	// Re-baselined 2026-12-07 for the pl-0039 retention bar: the offense now
	// keeps an offensive board against the rebounder's own two-point-attempt
	// and offensive-rebound rates, so more trips reach a putback. oreb 0.079495
	// -> 0.121625, initial 0.781120 -> 0.731551, transition 0.139385 -> 0.146824.
	// All three re-measured seed=1..40.
	if math.Abs(initialShare-0.731551) > band {
		t.Errorf("initial share drifted: got %.6f, want %.6f ± %.2f", initialShare, 0.731551, band)
	}
	// PIN: re-baseline if a future within-possession-generation change moves this
	if math.Abs(orebShare-0.121625) > band {
		t.Errorf("oreb_continuation share drifted: got %.6f, want %.6f ± %.2f", orebShare, 0.121625, band)
	}
	// PIN: re-baseline if a future within-possession-generation change moves this
	if math.Abs(transitionShare-0.146824) > band {
		t.Errorf("transition share drifted: got %.6f, want %.6f ± %.2f", transitionShare, 0.146824, band)
	}

	// Permanent invariants (not pinned/re-baselined): the three origin shares
	// must always partition total FGA, and the sweep must have produced
	// attempts at all.
	sum := initialShare + orebShare + transitionShare
	if math.Abs(sum-1.0) > 1e-9 {
		t.Errorf("origin shares do not sum to 1.0: got %.9f", sum)
	}
	if total <= 0 {
		t.Errorf("total FGA count must be > 0, got %d", total)
	}
}
