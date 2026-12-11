package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/result"
)

// TestPutbackClockRollsThePeriod checks what a kept offensive board does when
// its step runs the clock out: periods 1 to 3 roll straight to the next one,
// and period 4 and overtime stay put at 1 second.
func TestPutbackClockRollsThePeriod(t *testing.T) {
	cases := []struct {
		period, clock, step   int
		wantPeriod, wantClock int
		wantRolled            bool
	}{
		{3, 5, 3, 3, 2, false},
		{3, 2, 2, 4, 720, true},
		{1, 1, 3, 2, 720, true},
		{4, 2, 3, 4, 1, false},
		{5, 1, 1, 5, 1, false},
	}
	for _, c := range cases {
		gs := &gameState{period: c.period, clock: c.clock}
		gs.putbackClock(c.step)
		if gs.period != c.wantPeriod || gs.clock != c.wantClock || gs.periodRolled != c.wantRolled {
			t.Errorf("period %d clock %d step %d: got period %d clock %d rolled %v, want %d %d %v",
				c.period, c.clock, c.step, gs.period, gs.clock, gs.periodRolled,
				c.wantPeriod, c.wantClock, c.wantRolled)
		}
	}
}

// TestPutbackRollKeepsPointsInOldPeriod checks that a basket later in the trip
// counts in the period the trip started in.
func TestPutbackRollKeepsPointsInOldPeriod(t *testing.T) {
	gs := &gameState{period: 2, clock: 1}
	gs.putbackClock(1)
	gs.emit(result.Event{Kind: result.EventShotMake, Period: gs.period, Clock: gs.clock})
	if e := gs.events[0]; e.Period != 2 || e.Clock != 0 {
		t.Errorf("event logged at period %d clock %d, want period 2 clock 0", e.Period, e.Clock)
	}
}
