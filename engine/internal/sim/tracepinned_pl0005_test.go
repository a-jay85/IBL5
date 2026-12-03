package sim

import (
	"encoding/json"
	"sort"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0005In is one capture input: the rand_int bound and the raw draws the
// routine consumed, in draw order.
type pl0005In struct {
	Max  int   `json:"max"`
	Rand []int `json:"rand"`
}

// pl0005Out is one capture output: the routine's return value.
type pl0005Out struct {
	Ret int `json:"ret"`
}

// requireKeys fails the test when the raw capture object lacks any named key.
// The test never guesses a field name.
func requireKeys(t *testing.T, i int, side string, raw json.RawMessage, keys ...string) {
	t.Helper()
	var m map[string]json.RawMessage
	if err := json.Unmarshal(raw, &m); err != nil {
		t.Fatalf("record %d: decode %s: %v", i, side, err)
	}
	for _, k := range keys {
		if _, ok := m[k]; !ok {
			present := make([]string, 0, len(m))
			for p := range m {
				present = append(present, p)
			}
			sort.Strings(present)
			t.Fatalf("record %d: capture %s has no %q field (keys present: %v); stop and record this blocker", i, side, k, present)
		}
	}
}

// TestTracePinnedPl0005RandInt replays every capture record through randInt
// and asserts the result equals the captured return exactly, from one raw draw
// equal to in.rand[0].
func TestTracePinnedPl0005RandInt(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0005.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	for i, rec := range c.Records {
		requireKeys(t, i, "in", rec.In, "max", "rand")
		requireKeys(t, i, "out", rec.Out, "ret")
		var in pl0005In
		var out pl0005Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(in.Rand) != 1 {
			t.Fatalf("record %d: want 1 raw draw in the input, got %d", i, len(in.Rand))
		}
		bound := in.Max
		if bound >= 1 && (out.Ret < 1 || out.Ret > bound) {
			t.Fatalf("record %d: capture ret %d is outside 1..%d, so in.max is not the bound; stop and record this blocker", i, out.Ret, bound)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		if got := randInt(r, bound); got != out.Ret {
			t.Fatalf("record %d: randInt(%d) = %d, capture ret = %d", i, bound, got, out.Ret)
		}
		draws := r.Draws()
		if len(draws) != 1 || draws[0].API != "raw" || draws[0].Value != in.Rand[0] {
			t.Fatalf("record %d: draws %v, want one raw draw equal to in.rand[0] = %v", i, draws, in.Rand)
		}
	}
}

// TestTracePinnedPl0005FreeThrowRoll replays every bound-1000 capture record
// through rollMake, the free-throw make roll. JSB rolls both make rolls (field
// goal and free throw) through rand_int with bound 1000, so each such record
// is one roll. The capture holds no free-throw rating, so the test pins the
// draw and the make edge: one raw draw logged under sim.randInt, labeled
// FUN_0047f5a0 in DrawSites, and at fatigue 1.0 a shot value equal to the
// captured roll makes while one point below it misses.
func TestTracePinnedPl0005FreeThrowRoll(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0005.jsonl")
	if got := DrawSites["sim.randInt"]; got != "FUN_0047f5a0" {
		t.Fatalf("DrawSites[sim.randInt] = %q, want FUN_0047f5a0", got)
	}
	if _, ok := DrawSites["sim.rollMake"]; ok {
		t.Fatal("DrawSites lists sim.rollMake; the free-throw roll must draw through randInt")
	}
	rolls := 0
	for i, rec := range c.Records {
		requireKeys(t, i, "in", rec.In, "max", "rand")
		requireKeys(t, i, "out", rec.Out, "ret")
		var in pl0005In
		var out pl0005Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if in.Max != 1000 {
			continue
		}
		if len(in.Rand) != 1 {
			t.Fatalf("record %d: want 1 raw draw in the input, got %d", i, len(in.Rand))
		}
		rolls++
		for _, edge := range []struct {
			value float64
			made  bool
		}{{float64(out.Ret), true}, {float64(out.Ret - 1), false}} {
			r, err := rng.NewReplay(in.Rand)
			if err != nil {
				t.Fatalf("record %d: replay: %v", i, err)
			}
			if got := rollMake(edge.value, 1.0, r); got != edge.made {
				t.Fatalf("record %d: rollMake(%v, 1.0) = %v with captured roll %d, want %v", i, edge.value, got, out.Ret, edge.made)
			}
			d := r.Draws()
			if len(d) != 1 || d[0].API != "raw" || d[0].Value != in.Rand[0] || d[0].Caller != "sim.randInt" {
				t.Fatalf("record %d: draws %+v, want one raw draw %d from sim.randInt", i, d, in.Rand[0])
			}
		}
	}
	if rolls == 0 {
		t.Fatal("capture holds no bound-1000 records")
	}
}
