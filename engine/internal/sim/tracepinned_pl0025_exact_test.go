package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0025ExactIn is one capture input: the scale and the single raw draw the
// routine consumes.
type pl0025ExactIn struct {
	Param float64 `json:"param"`
	Rand  []int   `json:"rand"`
}

// pl0025ExactOut is one capture output: the scaled draw. A bare JSON integer
// decodes as a float.
type pl0025ExactOut struct {
	Value float64 `json:"value"`
}

// TestTracePinnedPl0025ExactValue replays every capture record through
// scaledDraw and asserts the scaled result equals the capture exactly, with
// one draw whose raw value equals in.rand[0]. Records at the and-one floor
// scale also replay through bucket3Weight's floor branch.
func TestTracePinnedPl0025ExactValue(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0025.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	floor := 0
	for i, rec := range c.Records {
		var in pl0025ExactIn
		var out pl0025ExactOut
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(in.Rand) != 1 {
			t.Fatalf("record %d: want 1 raw draw in the input, got %d", i, len(in.Rand))
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := scaledDraw(r.Float64(), in.Param)
		if got != out.Value {
			t.Fatalf("record %d: scaledDraw = %v, capture value = %v", i, got, out.Value)
		}
		if want := pl0025Scaled(pl0025In(in)); want != out.Value {
			t.Fatalf("record %d: scaled raw draw = %v, capture value = %v", i, want, out.Value)
		}
		draws := r.Draws()
		if len(draws) != 1 || draws[0].Value != in.Rand[0] {
			t.Fatalf("record %d: draws %v, input rand %v", i, draws, in.Rand)
		}
		if in.Param == andOneBucketFloor {
			floor++
			rf, err := rng.NewReplay(in.Rand)
			if err != nil {
				t.Fatalf("record %d: floor replay: %v", i, err)
			}
			if w := bucket3Weight(0, -1, 0, false, rf); w != got {
				t.Fatalf("record %d: bucket3Weight floor = %v, scaled draw = %v", i, w, got)
			}
			if n := len(rf.Draws()); n != 1 {
				t.Fatalf("record %d: bucket3Weight floor took %d draws, want 1", i, n)
			}
		}
	}
	if floor == 0 {
		t.Fatal("no record uses andOneBucketFloor")
	}
}
