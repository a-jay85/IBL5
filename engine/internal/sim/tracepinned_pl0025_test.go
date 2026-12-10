package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

type pl0025In struct {
	Param float64 `json:"param"`
	Rand  []int   `json:"rand"`
}

type pl0025Out struct {
	Value float64 `json:"value"`
}

// pl0025Scaled returns the scaled draw for a record's single raw draw.
func pl0025Scaled(in pl0025In) float64 {
	return scaledDraw(float64(in.Rand[0])*(1.0/(rng.RawMax+1)), in.Param)
}

// TestTracePinnedPl0025ScaledDraw replays every captured call through
// scaledDraw and checks the draw count, the raw value used, and that the
// scaled draw equals the captured out.value. Records at the
// and-one floor scale also replay through bucket3Weight's floor branch, so the
// production call site is held to the same one-draw contract.
func TestTracePinnedPl0025ScaledDraw(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0025.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	floorHits := 0
	for i, rec := range c.Records {
		var in pl0025In
		var out pl0025Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(in.Rand) != 1 {
			t.Fatalf("record %d: rand count = %d, want 1", i, len(in.Rand))
		}
		if got := pl0025Scaled(in); got != out.Value {
			t.Fatalf("record %d: scaled draw %v, captured value %v (rand %d, param %v)", i, got, out.Value, in.Rand[0], in.Param)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		_ = scaledDraw(r.Float64(), in.Param)
		checkPl0025Draws(t, i, r, in.Rand)
		if in.Param == andOneBucketFloor {
			floorHits++
			rf, err := rng.NewReplay(in.Rand)
			if err != nil {
				t.Fatalf("record %d: floor replay: %v", i, err)
			}
			_ = bucket3Weight(0, -1, 0, false, rf)
			checkPl0025Draws(t, i, rf, in.Rand)
		}
	}
	if floorHits == 0 {
		t.Fatal("no captured call uses the and-one floor scale")
	}
}

// checkPl0025Draws fails unless r logged exactly the captured draws and the
// first one used the captured raw value in.rand[0].
func checkPl0025Draws(t *testing.T, i int, r *rng.RNG, rand []int) {
	t.Helper()
	draws := r.Draws()
	if len(draws) != len(rand) {
		t.Fatalf("record %d: draws = %d, captured %d", i, len(draws), len(rand))
	}
	if draws[0].Value != rand[0] {
		t.Fatalf("record %d: draw value %d, captured %d", i, draws[0].Value, rand[0])
	}
}

// TestBucket3WeightFloorUsesScaledDraw pins that the floor branch takes one
// draw scaled by andOneBucketFloor and the positive branch takes none.
func TestBucket3WeightFloorUsesScaledDraw(t *testing.T) {
	r, err := rng.NewReplay([]int{16384})
	if err != nil {
		t.Fatal(err)
	}
	if got := bucket3Weight(0, -1, 0, false, r); got != 0.5*andOneBucketFloor {
		t.Fatalf("floor branch = %v, want %v", got, 0.5*andOneBucketFloor)
	}
	if n := len(r.Draws()); n != 1 {
		t.Fatalf("floor branch draws = %d, want 1", n)
	}

	rh, err := rng.NewReplay([]int{16384})
	if err != nil {
		t.Fatal(err)
	}
	if got := bucket3Weight(0.5, 0, -10, true, rh); got != 0.5*andOneBucketFloor {
		t.Fatalf("half-court floor = %v, want %v", got, 0.5*andOneBucketFloor)
	}
	if n := len(rh.Draws()); n != 1 {
		t.Fatalf("half-court floor draws = %d, want 1", n)
	}

	rp, err := rng.NewReplay([]int{16384})
	if err != nil {
		t.Fatal(err)
	}
	want := 4*d90MakeShareQuarter + 0.5
	if got := bucket3Weight(0.5, 4, 0, false, rp); got != want {
		t.Fatalf("positive branch = %v, want %v", got, want)
	}
	if n := len(rp.Draws()); n != 0 {
		t.Fatalf("positive branch draws = %d, want 0", n)
	}
}
