package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0005ThreePtPath runs one threePtShot on a replay stream and returns its
// result and the events it emitted. Each call builds fresh teams.
type pl0005ThreePtPath struct {
	name string
	sv   float64
	pad  int
}

func (p pl0005ThreePtPath) run(r *rng.RNG) (threePtResult, []result.Event) {
	offense, defense := twoTeams()
	gs := &gameState{rng: r, period: 1, clock: 600}
	res := gs.threePtShot(offense, defense, offense.players[0], defense.players[0], p.sv, result.OriginInitial, 0)
	return res, gs.events
}

// pl0005ThreePtPaths are the two branches that roll the 3-point shooting foul:
// a made 3 (shot value above every make roll) and an unblocked missed 3 (shot
// value 0 on a pad stream that never blocks).
func pl0005ThreePtPaths() []pl0005ThreePtPath {
	return []pl0005ThreePtPath{
		{name: "made 3", sv: 2000, pad: pl0032BlockPad},
		{name: "missed 3", sv: 0, pad: pl0032BlockPad},
	}
}

// pl0005PadStream returns n copies of pad.
func pl0005PadStream(n, pad int) []int {
	values := make([]int, n)
	for i := range values {
		values[i] = pad
	}
	return values
}

// pl0005FoulSlot runs p on a pad stream and returns the index of its one
// shooting-foul draw.
func pl0005FoulSlot(t *testing.T, p pl0005ThreePtPath) int {
	t.Helper()
	r, err := rng.NewReplay(pl0005PadStream(256, p.pad))
	if err != nil {
		t.Fatal(err)
	}
	p.run(r)
	slot := -1
	for i, d := range r.Draws() {
		if d.Caller == "sim.threePtFoulRoll" {
			if slot >= 0 {
				t.Fatalf("%s: two shooting-foul draws (%d and %d)", p.name, slot, i)
			}
			slot = i
		}
	}
	if slot < 0 {
		t.Fatalf("%s: no shooting-foul draw on the pad stream", p.name)
	}
	return slot
}

// TestTracePinnedPl0005ThreePtFoulRoll replays every capture record. For each
// record it asserts that randInt on in.rand returns out.ret exactly. Then it
// puts the same raw value in the shooting-foul slot of a made 3 and of an
// unblocked missed 3, and replays threePtShot. Every draw threePtShot makes
// must be api "raw". The foul draw must be the record's value, logged under
// sim.threePtFoulRoll, which DrawSites labels FUN_005c6100. The foul fires
// exactly when raw × 1/32768 is below 0.01, which is raw 327 or less.
func TestTracePinnedPl0005ThreePtFoulRoll(t *testing.T) {
	if got := DrawSites["sim.threePtFoulRoll"]; got != "FUN_005c6100" {
		t.Fatalf("DrawSites[sim.threePtFoulRoll] = %q, want FUN_005c6100", got)
	}
	if _, ok := DrawSites["sim.(*gameState).threePtShot"]; ok {
		t.Fatal("DrawSites lists threePtShot; its foul rolls must draw through threePtFoulRoll")
	}
	c := jsbtrace.MustLoad(t, "pl-0005.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	paths := pl0005ThreePtPaths()
	slots := make([]int, len(paths))
	for k, p := range paths {
		slots[k] = pl0005FoulSlot(t, p)
	}
	fired, quiet := 0, 0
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
		ri, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		if got := randInt(ri, in.Max); got != out.Ret {
			t.Fatalf("record %d: randInt(%d) = %d, capture ret = %d", i, in.Max, got, out.Ret)
		}
		raw := in.Rand[0]
		wantFoul := raw <= 327
		if wantFoul {
			fired++
		} else {
			quiet++
		}
		for k, p := range paths {
			values := pl0005PadStream(256, p.pad)
			values[slots[k]] = raw
			r, err := rng.NewReplay(values)
			if err != nil {
				t.Fatalf("%s record %d: replay: %v", p.name, i, err)
			}
			res, events := p.run(r)
			d := r.Draws()
			if len(d) <= slots[k] {
				t.Fatalf("%s record %d: took %d draws, want the foul draw at %d", p.name, i, len(d), slots[k])
			}
			if got := d[slots[k]]; got.API != "raw" || got.Value != raw || got.Caller != "sim.threePtFoulRoll" {
				t.Fatalf("%s record %d: foul draw = %+v, want raw %d from sim.threePtFoulRoll", p.name, i, got, raw)
			}
			for j, dr := range d {
				if dr.API != "raw" {
					t.Fatalf("%s record %d: draw %d = %+v, want api raw", p.name, i, j, dr)
				}
			}
			ftTrips := 0
			for _, e := range events {
				if e.Kind == result.EventFreeThrow {
					ftTrips++
				}
			}
			switch p.sv {
			case 2000:
				if res != threePtMade {
					t.Fatalf("%s record %d: result %v, want threePtMade", p.name, i, res)
				}
			default:
				want := threePtMissed
				if wantFoul {
					want = threePtFouled
				}
				if res != want {
					t.Fatalf("%s record %d: raw %d gives %v, want %v", p.name, i, raw, res, want)
				}
			}
			if (ftTrips > 0) != wantFoul {
				t.Fatalf("%s record %d: raw %d gives %d free-throw trips, want foul %v", p.name, i, raw, ftTrips, wantFoul)
			}
		}
	}
	if fired == 0 || quiet == 0 {
		t.Fatalf("capture covers fired=%d quiet=%d foul rolls, want both sides", fired, quiet)
	}
}

// TestThreePtFoulRollScalesRaw pins the shooting-foul roll's scaling: raw ×
// 1/32768 must sit strictly below the 0.01 cut. 327/32768 is just under it and
// 328/32768 is just over.
func TestThreePtFoulRollScalesRaw(t *testing.T) {
	for _, tc := range []struct {
		raw  int
		want bool
	}{{0, true}, {327, true}, {328, false}, {rng.RawMax, false}} {
		r, err := rng.NewReplay([]int{tc.raw})
		if err != nil {
			t.Fatal(err)
		}
		if got := threePtFoulRoll(r); got != tc.want {
			t.Errorf("raw %d: fires %v, want %v", tc.raw, got, tc.want)
		}
		if d := r.Draws(); len(d) != 1 || d[0].API != "raw" || d[0].Caller != "sim.threePtFoulRoll" {
			t.Errorf("raw %d: draws %+v, want one raw draw from sim.threePtFoulRoll", tc.raw, d)
		}
	}
}
