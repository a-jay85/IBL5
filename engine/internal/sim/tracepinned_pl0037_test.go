package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

type pl0037In struct {
	Rand      []int `json:"rand"`
	Eng4be4In int   `json:"eng_4be4_in"`
}

type pl0037Out struct {
	Ret     int `json:"ret"`
	Eng4be4 int `json:"eng_4be4"`
	Eng4c08 int `json:"eng_4c08"`
}

// pl0037Draw is one expected draw: the Go caller and the DrawSites label it
// must carry.
type pl0037Draw struct {
	caller string
	label  string
}

var (
	pl0037Head = []pl0037Draw{
		{"sim.reboundTeamRollDraw", "FUN_005c6100"},
		{"sim.rebounderSlot", "FUN_005c6100"},
		{"sim.randInt", "FUN_0047f5a0"},
		{"sim.reboundFollowRoll", "FUN_005c6100"},
	}
	pl0037DefText = []pl0037Draw{
		{"sim.defensiveReboundTextDraws", "FUN_005c6100"},
		{"sim.defensiveReboundTextDraws", "FUN_005c6100"},
		{"sim.defensiveReboundTextDraws", "FUN_005c6100"},
	}
	pl0037OffTail = []pl0037Draw{
		{"sim.reboundRetentionRoll", "FUN_005c6100"},
		{"sim.offensiveReboundTextDraws", "FUN_005c6100"},
		{"sim.offensiveReboundTextDraws", "FUN_005c6100"},
		{"sim.offensiveReboundTextDraws", "FUN_005c6100"},
	}
	pl0037ClockStep = pl0037Draw{"sim.randInt", "FUN_0047f5a0"}
)

// TestTracePinnedPl0037ReboundRoutine replays every pl-0037 record (the whole
// rebound routine) through the port: the team roll, the rebounder pick, then
// reboundTail. Each record's in.rand is the replay stream, and the port must
// take every captured draw, in order, under the expected Go caller and
// DrawSites label, with no draw left over.
//
// The rebound-follow cut is checked from the inputs alone: the roll passes
// exactly when the record holds more than the four head draws.
//
// The capture lacks the team rebound strengths (the team pick and the
// retention threshold) and the per-slot rebounder weights. So the test reads
// the team pick and the retention result from the draw count: 7 draws is a
// defensive board, 8 an offensive board the offense lost, 9 one it kept. A
// 4-draw record must give the same result for either team. The retention roll
// is then checked against the threshold's floor (a lost board's roll must be
// at least 0.25) and ceiling (a kept board's roll must be below 0.75), the
// bounds orebProbability holds to.
//
// With that, out.ret and out.eng_4be4 must equal the port's retained and armed
// results exactly on every record. out.eng_4c08, the rebounder slot, needs the
// missing weights, so the test only holds it to 1..5.
func TestTracePinnedPl0037ReboundRoutine(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0037.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	counts := map[int]int{}
	for i, rec := range c.Records {
		var in pl0037In
		var out pl0037Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if in.Eng4be4In != 0 {
			t.Fatalf("record %d: fast-break flag already set on entry (%d)", i, in.Eng4be4In)
		}
		if out.Eng4c08 < slotPG || out.Eng4c08 > slotC {
			t.Fatalf("record %d: rebounder slot %d outside 1..5", i, out.Eng4c08)
		}
		n := len(in.Rand)
		if n < len(pl0037Head) {
			t.Fatalf("record %d: %d draws, want at least %d", i, n, len(pl0037Head))
		}
		pass := float64(in.Rand[3])*(1.0/(rng.RawMax+1)) > reboundFollowThreshold
		if pass != (n > len(pl0037Head)) {
			t.Fatalf("record %d: follow roll raw %d passes the cut = %v, but the record holds %d draws", i, in.Rand[3], pass, n)
		}
		counts[n]++

		var sides []bool
		retainP := 0.5
		switch n {
		case 4:
			sides = []bool{false, true}
		case 7:
			sides = []bool{false}
		case 8:
			sides = []bool{true}
			retainP = 0.25 // a lost board's roll sits at or above the floor
		case 9:
			sides = []bool{true}
			retainP = 0.75 // a kept board's roll sits below the ceiling
		default:
			t.Fatalf("record %d: %d draws, want 4, 7, 8 or 9", i, n)
		}

		for _, offenseWon := range sides {
			r, err := rng.NewReplay(in.Rand)
			if err != nil {
				t.Fatalf("record %d: replay: %v", i, err)
			}
			_ = reboundTeamRollDraw(r)
			var cum [6]float64
			for s := 1; s <= 5; s++ {
				cum[s] = float64(s)
			}
			if slot := rebounderSlot(cum, r).slot; slot < slotPG || slot > slotC {
				t.Fatalf("record %d: rebounder slot %d outside 1..5", i, slot)
			}
			tail := reboundTail(r, offenseWon, retainP)

			want := append([]pl0037Draw{}, pl0037Head...)
			switch {
			case n == 7:
				want = append(want, pl0037DefText...)
			case n >= 8:
				want = append(want, pl0037OffTail...)
				if n == 9 {
					want = append(want, pl0037ClockStep)
				}
			}
			d := r.Draws()
			if len(d) != n || len(want) != n {
				t.Fatalf("record %d (offense won %v): port took %d draws, capture holds %d", i, offenseWon, len(d), n)
			}
			for k := range d {
				if d[k].API != "raw" || d[k].Value != in.Rand[k] || d[k].Caller != want[k].caller {
					t.Fatalf("record %d draw %d = %+v, want raw %d from %s", i, k, d[k], in.Rand[k], want[k].caller)
				}
				if got := DrawSites[d[k].Caller]; got != want[k].label {
					t.Fatalf("record %d draw %d: DrawSites[%q] = %q, want %s", i, k, d[k].Caller, got, want[k].label)
				}
			}

			ret := 0
			if tail.retained {
				ret = 1
			}
			armed := 0
			if tail.armed {
				armed = 1
			}
			if ret != out.Ret || armed != out.Eng4be4 {
				t.Fatalf("record %d (offense won %v): ret %d, fast break %d; capture ret %d, fast break %d",
					i, offenseWon, ret, armed, out.Ret, out.Eng4be4)
			}
			wantStep := 0
			if n == 9 {
				wantStep = int(float64(in.Rand[8])*(1.0/(rng.RawMax+1))*retainedBoardClockMax) + 1
			}
			if tail.clockStep != wantStep {
				t.Fatalf("record %d: clock step %d, want %d", i, tail.clockStep, wantStep)
			}
		}
	}
	for _, n := range []int{4, 7, 8, 9} {
		if counts[n] == 0 {
			t.Fatalf("branch coverage: no %d-draw record (counts %v)", n, counts)
		}
	}
	t.Logf("records by draw count: %v", counts)
}
