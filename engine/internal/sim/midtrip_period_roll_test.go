package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// TestSpendClockRollsThePeriodMidTrip pins JSB's clock update on a kept
// offensive board that runs out the clock. In periods 1 to 3 the period rolls
// and the trip's closing step comes off the new period's clock. From period 4
// on the roll is undone and the clock keeps 1 second.
func TestSpendClockRollsThePeriodMidTrip(t *testing.T) {
	for period := 1; period <= 3; period++ {
		gs := &gameState{period: period, clock: 2}
		gs.spendClock(3, true)
		if gs.period != period+1 || gs.clock != 720 || !gs.periodEnded {
			t.Fatalf("period %d: board left period %d, clock %d, ended %v; want %d, 720, true",
				period, gs.period, gs.clock, gs.periodEnded, period+1)
		}
		gs.spendClock(10, false)
		if gs.period != period+1 || gs.clock != 710 || !gs.periodEnded {
			t.Fatalf("period %d: closing step left period %d, clock %d, ended %v; want %d, 710, true",
				period, gs.period, gs.clock, gs.periodEnded, period+1)
		}
	}
	for period := 4; period <= 6; period++ {
		gs := &gameState{period: period, clock: 2}
		gs.spendClock(2, true)
		if gs.period != period || gs.clock != 1 || gs.periodEnded {
			t.Fatalf("period %d: board left period %d, clock %d, ended %v; want %d, 1, false",
				period, gs.period, gs.clock, gs.periodEnded, period)
		}
	}
}

// TestEventsAfterMidTripRollBelongToTheEndedPeriod pins which period a trip's
// later events count in. JSB writes a period's points once its last trip is
// over, so a basket scored after the roll is still the old period's.
func TestEventsAfterMidTripRollBelongToTheEndedPeriod(t *testing.T) {
	gs := &gameState{period: 2, clock: 1}
	gs.spendClock(1, true)
	gs.emit(result.Event{Kind: result.EventShotMake, Period: gs.period, Clock: gs.clock})
	if e := gs.events[0]; e.Period != 2 || e.Clock != 0 {
		t.Fatalf("event at period %d clock %d, want period 2 clock 0", e.Period, e.Clock)
	}
}

// TestMidTripRollShortensTheNextPeriod plays whole games until it has seen
// several mid-trip rolls. Every period opens on a full clock except one that
// follows such a roll in periods 1 to 3, and the box score's quarters always
// match the points tallied live.
func TestMidTripRollShortensTheNextPeriod(t *testing.T) {
	for name, b := range map[string]bundle.Bundle{"rich": richBundle(), "rotation": rotationBundle()} {
		t.Run(name, func(t *testing.T) { checkMidTripRolls(t, b) })
	}
}

func checkMidTripRolls(t *testing.T, b bundle.Bundle) {
	short, scoredAfterRoll := 0, 0
	for seed := uint64(1); seed <= 400; seed++ {
		gr, _, visitor, home := simGame(b, b.Schedule[0], rng.New(seed))
		opened := map[int]bool{}
		rolled := map[int]bool{} // periods that ended mid-trip
		for _, ev := range gr.Events {
			switch ev.Kind {
			case result.EventPeriodBoundary, result.EventSubstitution:
				// Period-end substitutions sit at clock 0 after any roll.
			case result.EventPossessionStart:
				if opened[ev.Period] {
					continue
				}
				opened[ev.Period] = true
				full := periodStartSeconds(ev.Period)
				if ev.Clock == full {
					continue
				}
				short++
				if ev.Period < 2 || ev.Period > 4 || ev.Clock < full-60 || ev.Clock > full || !rolled[ev.Period-1] {
					t.Fatalf("seed %d: period %d opens at clock %d", seed, ev.Period, ev.Clock)
				}
			default:
				if ev.Clock == 0 {
					rolled[ev.Period] = true
					if ev.Kind == result.EventShotMake || ev.FTMade > 0 {
						scoredAfterRoll++
					}
				}
			}
		}
		for p := range rolled {
			if p > 3 {
				t.Fatalf("seed %d: period %d ended mid-trip", seed, p)
			}
		}
		for i, ts := range []*teamState{visitor, home} {
			tb := gr.TeamBoxes[i]
			got := append([]int{tb.Q1, tb.Q2, tb.Q3, tb.Q4}, tb.OT...)
			for p, want := range ts.quarters {
				if got[p] != want {
					t.Fatalf("seed %d: team %d period %d box %d, live %d", seed, tb.TeamID, p+1, got[p], want)
				}
			}
		}
	}
	if short == 0 || scoredAfterRoll == 0 {
		t.Fatalf("saw %d short periods and %d baskets after a mid-trip roll, want both", short, scoredAfterRoll)
	}
	t.Logf("%d short periods, %d baskets after a roll", short, scoredAfterRoll)
}
