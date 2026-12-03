package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/result"
)

// --- J24 §1d: steal-gating partition (faithful code-7 routing) --------------
//
// gameloop.go routes each possession's clock-drain step off the PRIOR
// possession's possOutcome (possession.go): when the prior possession ended in
// a steal (possSteal), THIS possession runs the SAME opening roll
// (transitionOpening) as a DRB-armed possession (captured once as
// gs.stealPushFired). Gate pass → transitionPushStep ∈ {3,4,5}s (code-7 class,
// rand_int(3)+2 with rand_int's 1-based range);
// gate fail → possessionTime() ∈ [4,24]s (half-court jitter; J25 walkback,
// baseTimeMid 17.7 -> 16.0 narrows ceiling 27 -> 24). The union of
// both outcomes is [3,24]. The old ungated {0,1,2}s steal-class routing was
// the J24 §1d wrong-class stand-in and is removed.
//
// These tests drive full games (Simulate) and reconstruct each possession's
// step from consecutive EventPossessionStart clock values, so they exercise
// the real gameloop.go routing rather than re-implementing it.

// possessionSegment is one possession's slice of the event stream: the events
// from its EventPossessionStart (exclusive) up to (but not including) the next
// possession's EventPossessionStart, or the period boundary.
type possessionSegment struct {
	period int
	clock  int // gs.clock AT the possession's start (seconds remaining)
	events []result.Event
}

// possessionSegments splits a game's event stream into per-possession
// segments, grouping by period so a step is only computed between two
// possessions in the SAME period (a period boundary is not a possession step).
func possessionSegments(events []result.Event) []possessionSegment {
	var segs []possessionSegment
	for _, e := range events {
		if e.Kind == result.EventPossessionStart {
			segs = append(segs, possessionSegment{period: e.Period, clock: e.Clock})
			continue
		}
		if len(segs) == 0 {
			continue
		}
		segs[len(segs)-1].events = append(segs[len(segs)-1].events, e)
	}
	return segs
}

// keptBoardClockAllowance is the most clock a possession's offensive boards
// can take mid-trip: a kept offensive board runs its own clock step of 1 to
// retainedBoardClockMax seconds before the trip goes on (parity row pl-0037).
// The events do not show which boards were kept, so every offensive board
// counts. The loop's own step is then at most the clock delta minus this.
func keptBoardClockAllowance(evs []result.Event) int {
	n := 0
	for _, e := range evs {
		if e.Kind == result.EventRebound && e.OffensiveRebound {
			n++
		}
	}
	return n * retainedBoardClockMax
}

// segmentOutcome maps a possession segment's terminal event to the possOutcome
// it must have returned, mirroring classifyEnding (transition_test.go) but
// resolved to the 3-valued type this phase introduces.
func segmentOutcome(evs []result.Event) possOutcome {
	dreb, steal, _ := classifyEnding(evs)
	switch {
	case steal:
		return possSteal
	case dreb:
		return possDRB
	default:
		return possNormal
	}
}

// TestStealClassStepRange drives many seeded full games and checks every
// possession immediately following a steal-ending possession (same period)
// drains the clock by a step in [3,24] — the union of the gate-pass code-7
// class {3,4,5}s (transitionPushStep) and the gate-fail half-court jitter [4,24].
//
// One-iteration offset (matches gameloop.go): segs[i] ending in a steal arms
// possSteal as the `prev` INPUT to segs[i+1]'s possession() call, and it is
// THAT value which selects segs[i+1]'s OWN step (clock[i+1]-clock[i+2]) — not
// segs[i]'s step. So the gating check below is offset by one segment from
// the steal-ending segment.
//
// Updated for J24 §1d steal-gating partition (was: step ∈ {0,1,2} for the old
// ungated steal class). Steps below 3 are now unreachable for steal-following
// possessions — step==3 is the LOWEST possible value (transitionPushStep min when the
// gate passes). Their absence would not be observable from the range check alone,
// but the step==3 liveness guard below asserts the gate-pass path fires.
func TestStealClassStepRange(t *testing.T) {
	b := richBundle()
	var stealFollowSteps int
	stepCounts := map[int]int{}
	for seed := uint64(1); seed <= 60; seed++ {
		g := Simulate(b, seed).Games[0]
		segs := possessionSegments(g.Events)
		for i := 0; i+2 < len(segs); i++ {
			if segs[i].period != segs[i+1].period || segs[i+1].period != segs[i+2].period {
				continue // step is undefined across a period boundary
			}
			if segmentOutcome(segs[i].events) != possSteal {
				continue
			}
			// segs[i] ended in a steal -> segs[i+1] runs with fbPending=true and
			// its OWN step (drained after it resolves) is either the gate-pass
			// code-7 class or the gate-fail half-court jitter.
			step := segs[i+1].clock - segs[i+2].clock
			stealFollowSteps++
			stepCounts[step]++
			if hi := 24 + keptBoardClockAllowance(segs[i+1].events); step < 3 || step > hi {
				t.Fatalf("seed %d: possession following a steal drained %ds, want in [3,%d] (union of gate-pass {3,4,5} and gate-fail half-court [4,24], plus kept offensive boards)", seed, step, hi)
			}
		}
	}
	if stealFollowSteps == 0 {
		t.Fatal("no steal-followed possessions observed over the seed sweep")
	}
	// Unambiguous gate-pass evidence: step==3 can ONLY come from
	// transitionPushStep (the code-7 gate-pass draw); possessionTime's floor is
	// 4 (rounded jitter >= 8, redraw rand_int(21)+3 >= 4), so step==3
	// is impossible on the gate-fail path. Its presence confirms the steal
	// gate-pass class is reachable through gameloop.go's §1d routing.
	if stepCounts[3] == 0 {
		t.Error("never observed step==3 following a steal-ended possession — the §1d gate-pass code-7 class ({3,4,5}s) appears unreachable")
	}
	// Gate-fail evidence: steps beyond the code-7 ceiling (>5) can only come
	// from possessionTime, confirming the gate-fail half-court path is also live.
	var sawBeyondGatePass bool
	for step := range stepCounts {
		if step > 5 {
			sawBeyondGatePass = true
			break
		}
	}
	if !sawBeyondGatePass {
		t.Error("never observed a step >5 following a steal-ended possession — the gate-fail half-court path appears unreachable")
	}
	t.Logf("steal-followed possession step distribution over %d seeds: %v", 60, stepCounts)
}

// --- J24 Phase 4: DRB-push step class ---------------------------------------
//
// A possession following a DRB-ending possession, WHEN the shared opening
// roll passes (captured into gs.drbPushFired by possession.go's fbPending
// branch — see transition_test.go's unit-level gate tests for the flag-only
// assertions), draws transitionPushStep ∈ {3,4,5}s instead of the half-court
// jittered step. Step 3 is UNAMBIGUOUS evidence the push class fired — it is
// below the half-court jitter's redraw floor of 4 (rand_int(21)+3), so it
// cannot arise from the gate-fail path. Steps 4-5 are ambiguous
// (both supports include them), so this test does not attempt to attribute
// every {4,5} to one class or the other — see the required unit-level
// flag-only assertions in transition_test.go for that.
//
// Lower bound: 3 since the push step moved to rand_int's 1-based range
// (was 2 under the IntN(3)+2 stand-in).
//
// Upper bound history: [2,23] at the original 13.65 center → widened to
// [2,27] at the provisional 17.7 center (J24 Phase 5 NO-GO re-center,
// tempo.go) → narrowed to [2,24] at the faithful 16.0 center (J25 walkback,
// baseTimeMid 17.7 -> 16.0). 16.0 > 13.65 so the union is still one wider
// than the original [2,23]; the half-court jitter's support [3,24] (Pin A,
// possession_pace_pin_test.go) sets the new ceiling.
func TestDRBPushClassStepRange(t *testing.T) {
	b := richBundle()
	var drbFollowSteps int
	stepCounts := map[int]int{}
	for seed := uint64(1); seed <= 60; seed++ {
		g := Simulate(b, seed).Games[0]
		segs := possessionSegments(g.Events)
		for i := 0; i+2 < len(segs); i++ {
			if segs[i].period != segs[i+1].period || segs[i+1].period != segs[i+2].period {
				continue // step is undefined across a period boundary
			}
			if segmentOutcome(segs[i].events) != possDRB {
				continue
			}
			// segs[i] ended in a defensive rebound -> segs[i+1] runs with
			// fbPending=true and its OWN step (drained after it resolves) is
			// either the DRB-push class (gate fired) or the half-court jitter
			// (gate failed) — see the one-iteration-offset note above
			// TestStealClassStepRange, which applies identically here.
			step := segs[i+1].clock - segs[i+2].clock
			drbFollowSteps++
			stepCounts[step]++
			if hi := 24 + keptBoardClockAllowance(segs[i+1].events); step < 3 || step > hi {
				t.Fatalf("seed %d: possession following a DRB drained %ds, want in [3,%d] (union of push {3,4,5} and half-court [4,24], plus kept offensive boards)", seed, step, hi)
			}
		}
	}
	if drbFollowSteps == 0 {
		t.Fatal("no DRB-followed possessions observed over the seed sweep")
	}
	t.Logf("DRB-followed possession step distribution over %d seeds: %v", 60, stepCounts)
	// Unambiguous push evidence: step==3 can ONLY come from the push class
	// (transitionPushStep), never from the half-court jitter (floor 4). Its presence
	// at material mass confirms the push class is actually reachable and
	// firing through the real gameloop routing, not just in the isolated
	// unit-level gate tests.
	if stepCounts[3] == 0 {
		t.Error("never observed step==3 following a DRB-ended possession — the DRB-push class ({3,4,5}s) appears unreachable through gameloop.go's routing")
	}
	// Gate-fail evidence: steps beyond the push class's ceiling (>5) can only
	// come from the half-court jitter, confirming the gate-fail path is also
	// live (transitionTriggerDenom=18 means the roll fails often even for
	// reasonably-rated TransOff, so both paths should show real mass).
	var sawBeyondPush bool
	for step := range stepCounts {
		if step > 5 {
			sawBeyondPush = true
			break
		}
	}
	if !sawBeyondPush {
		t.Error("never observed a step >5 following a DRB-ended possession — the gate-fail half-court path appears unreachable")
	}
}

// TestPossession_MadeShotReturnsNormal_DRBReturnsNotSteal is the Phase-3
// negative-path pin: a made-shot ending must return possNormal (no break
// armed), and a defensive-rebound ending whose rebound-follow roll passes must
// return possDRB — NOT possSteal. This distinguishes the two arming endings the
// old bool fbNext collapsed together.
func TestPossession_MadeShotReturnsNormal_DRBReturnsNotSteal(t *testing.T) {
	var seenMadeNormal, seenDRBNotSteal bool
	for seed := uint64(1); seed <= 400; seed++ {
		offense, defense := twoTeams()
		gs := &gameState{rng: seededReplay(t, seed), period: 1, clock: 500}
		outcome := possession(gs, offense, defense, 0, possNormal)
		dreb, steal, made := classifyEnding(gs.events)
		switch {
		case made && !dreb && !steal:
			if outcome != possNormal {
				t.Fatalf("seed %d: made-shot ending returned %v, want possNormal", seed, outcome)
			}
			seenMadeNormal = true
		case dreb:
			want, ok := drbEndingOutcome(gs.rng)
			if !ok {
				t.Fatalf("seed %d: defensive-rebound ending took no rebound-follow roll", seed)
			}
			if outcome != want {
				t.Fatalf("seed %d: defensive-rebound ending returned %v, want %v", seed, outcome, want)
			}
			if outcome == possSteal {
				t.Fatalf("seed %d: defensive-rebound ending returned possSteal", seed)
			}
			if outcome == possDRB {
				seenDRBNotSteal = true
			}
		}
	}
	if !seenMadeNormal {
		t.Error("never observed a made-shot possession returning possNormal")
	}
	if !seenDRBNotSteal {
		t.Error("never observed a defensive-rebound possession returning possDRB (not possSteal)")
	}
}

// TestFullGameTerminationWithStealFastClass drives a wide seed sweep of full
// games through Simulate and asserts every one completes: step==0 is
// reachable under the steal class (gs.clock -= 0 is a no-op), but the loop
// still terminates because a chain of steal-armed step==0 possessions cannot
// recur unboundedly — each fast-break possession either scores, turns the
// ball over some other way, or ends in a fresh (non-guaranteed) steal/DRB,
// and the NEXT possession's step is drawn fresh from that new outcome. A
// genuine unbounded loop would hang this test (Go's default test timeout, no
// per-call bound needed here).
func TestFullGameTerminationWithStealFastClass(t *testing.T) {
	b := richBundle()
	for seed := uint64(1); seed <= 100; seed++ {
		res := Simulate(b, seed)
		if len(res.Games) == 0 {
			t.Fatalf("seed %d: no games produced", seed)
		}
		g := res.Games[0]
		var sawFinalBoundary bool
		for _, e := range g.Events {
			if e.Kind == result.EventPeriodBoundary {
				sawFinalBoundary = true
			}
		}
		if !sawFinalBoundary {
			t.Fatalf("seed %d: game produced no period-boundary event — did a period fail to terminate?", seed)
		}
		if len(g.TeamBoxes) != 2 {
			t.Fatalf("seed %d: expected 2 team boxes, got %d", seed, len(g.TeamBoxes))
		}
	}
}
