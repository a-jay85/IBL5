package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0025ClockStepCaller is the capture caller id of the half-court jitter
// draw inside the possession-clock update FUN_004e42e0. Its scale is the
// possession time pt.
const pl0025ClockStepCaller = 5129032

// pl0025RedrawPad stands in for the rand_int(21) redraw the half-court step
// takes when the rounded step lands on trunc(pt). That draw goes through
// FUN_0047f5a0, so pl-0025 does not log it and the replay pads it.
var pl0025RedrawPad = 16384

type pl0025ClockStepIn struct {
	Caller int     `json:"caller"`
	Param  float64 `json:"param"`
	Rand   []int   `json:"rand"`
}

type pl0025ClockStepOut struct {
	Ret   int      `json:"ret"`
	Value *float64 `json:"value"`
}

// TestTracePinnedPl0025ClockStep holds every capture record to one raw draw
// equal to the capture's ret and a scaled value equal to the capture's value.
// Every half-court clock-step record then replays through possessionTime with
// the captured pt. The port must take the jitter as one raw draw labeled
// FUN_005c6100, add pt/2, round half up and, on a hit of trunc(pt), take one
// rand_int(21) redraw. The test checks the returned step against the step the
// captured value gives. The transition-push step of the same routine draws
// through rand_int, so the capture holds none of its draws.
// TestTransitionPushStepDraw pins that path.
func TestTracePinnedPl0025ClockStep(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0025.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	var steps, redraws int
	for i, rec := range c.Records {
		var in pl0025ClockStepIn
		var out pl0025ClockStepOut
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(in.Rand) != 1 {
			t.Fatalf("record %d: want 1 raw draw in the input, got %d", i, len(in.Rand))
		}
		if out.Value == nil {
			t.Fatalf("record %d: capture holds no value", i)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		raw := r.Raw()
		if raw != out.Ret {
			t.Fatalf("record %d: raw draw %d, capture ret %d", i, raw, out.Ret)
		}
		value := float64(raw) * (1.0 / (rng.RawMax + 1)) * in.Param
		if value != *out.Value {
			t.Fatalf("record %d: scaled value %v, capture value %v", i, value, *out.Value)
		}
		if in.Caller != pl0025ClockStepCaller {
			continue
		}
		steps++

		pt := in.Param
		x := pt/2 + *out.Value
		want := int(x)
		if x-float64(want) >= 0.5 {
			want++
		}
		redraw := want == int(pt)
		if redraw {
			want = int(float64(pl0025RedrawPad)*(1.0/(rng.RawMax+1))*21) + 1 + 3
			redraws++
		}

		rp, err := rng.NewReplay([]int{in.Rand[0], pl0025RedrawPad})
		if err != nil {
			t.Fatalf("record %d: step replay: %v", i, err)
		}
		if got := possessionTime(pt, rp); got != want {
			t.Fatalf("record %d: possessionTime(%v) = %d, captured value %v gives %d", i, pt, got, *out.Value, want)
		}
		d := rp.Draws()
		wantDraws := 1
		if redraw {
			wantDraws = 2
		}
		if len(d) != wantDraws {
			t.Fatalf("record %d: possessionTime made draws %v, want %d", i, d, wantDraws)
		}
		if d[0].API != "raw" || d[0].Value != out.Ret || DrawSites[d[0].Caller] != "FUN_005c6100" {
			t.Fatalf("record %d: jitter draw %+v, want raw %d labeled FUN_005c6100", i, d[0], out.Ret)
		}
		if redraw && (d[1].API != "raw" || DrawSites[d[1].Caller] != "FUN_0047f5a0") {
			t.Fatalf("record %d: redraw %+v, want a raw draw labeled FUN_0047f5a0", i, d[1])
		}
	}
	if steps == 0 {
		t.Fatal("capture holds no half-court clock-step records")
	}
	t.Logf("%d records, %d half-court clock steps, %d redraws", len(c.Records), steps, redraws)
}

// TestTransitionPushStepDraw pins the code-7 step of the possession-clock
// update: one raw draw through rand_int(3), plus 2, so 3 to 5 seconds. Each
// case sits on a band edge of rand_int(3).
func TestTransitionPushStepDraw(t *testing.T) {
	cases := []struct{ raw, want int }{
		{0, 3}, {10922, 3}, {10923, 4}, {21845, 4}, {21846, 5}, {rng.RawMax, 5},
	}
	for _, tc := range cases {
		r, err := rng.NewReplay([]int{tc.raw})
		if err != nil {
			t.Fatalf("raw %d: replay: %v", tc.raw, err)
		}
		if got := transitionPushStep(r); got != tc.want {
			t.Fatalf("raw %d: transitionPushStep = %d, want %d", tc.raw, got, tc.want)
		}
		d := r.Draws()
		if len(d) != 1 || d[0].API != "raw" || d[0].Value != tc.raw || DrawSites[d[0].Caller] != "FUN_0047f5a0" {
			t.Fatalf("raw %d: draws %+v, want one raw draw labeled FUN_0047f5a0", tc.raw, d)
		}
	}
}
