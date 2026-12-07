package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0020In is one capture input: the live period number, the seconds left in
// that period, and the raw draws the call made. The stack words in args carry
// nothing the period read depends on, so the test ignores them.
type pl0020In struct {
	Period int   `json:"period"`
	Clock  int   `json:"clock"`
	Rand   []int `json:"rand"`
}

// TestTracePinnedPl0020PeriodGetter replays every record of the period read
// over a sim day of several games. The engine keeps the period in
// gameState.period, read by the forced-foul gate (forcedFoulFires) and every
// event. Each record must hold:
//
//   - The call draws nothing, and gameState.period at the captured period and
//     clock equals the returned period, exactly.
//   - The clock lies in 1..periodStartSeconds(period): a 720-second quarter
//     through regulationPeriods, a 300-second period in every overtime.
//   - Within one game the period never falls and never skips a number. A game
//     opens at period 1 with a full quarter on the clock, and only a game
//     opening may move the period back down.
func TestTracePinnedPl0020PeriodGetter(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0020.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	var prev pl0020In
	games := 0
	for i, rec := range c.Records {
		requireKeys(t, i, "in", rec.In, "args", "clock", "period", "rand")
		requireKeys(t, i, "out", rec.Out, "ret")
		var in pl0020In
		var out pl0005Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(in.Rand) != 0 {
			t.Fatalf("record %d: the period read made %d draws, want 0", i, len(in.Rand))
		}

		gs := &gameState{period: in.Period, clock: in.Clock}
		if gs.period != out.Ret {
			t.Fatalf("record %d: engine period = %d, capture ret = %d", i, gs.period, out.Ret)
		}

		if in.Period < 1 {
			t.Fatalf("record %d: period %d is below 1", i, in.Period)
		}
		start := periodStartSeconds(in.Period)
		if wantOT := in.Period > regulationPeriods; wantOT != (start == otSeconds) {
			t.Fatalf("record %d: period %d starts at %d seconds; overtime = %v", i, in.Period, start, wantOT)
		}
		if in.Clock < 1 || in.Clock > start {
			t.Fatalf("record %d: clock %d outside 1..%d for period %d", i, in.Clock, start, in.Period)
		}

		gameOpen := in.Period == 1 && in.Clock == periodStartSeconds(1)
		switch {
		case i == 0:
			if !gameOpen {
				t.Fatalf("record 0: (period %d, clock %d), want a game opening (1, %d)", in.Period, in.Clock, periodStartSeconds(1))
			}
			games++
		case in.Period < prev.Period || (in.Period == prev.Period && in.Clock > prev.Clock):
			if !gameOpen {
				t.Fatalf("record %d: (period %d, clock %d) runs back from (%d, %d) without a game opening", i, in.Period, in.Clock, prev.Period, prev.Clock)
			}
			games++
		case in.Period > prev.Period+1:
			t.Fatalf("record %d: period jumps from %d to %d", i, prev.Period, in.Period)
		}
		prev = in
	}
	if games < 2 {
		t.Fatalf("capture spans %d games; a sim-day capture should span several", games)
	}
}
