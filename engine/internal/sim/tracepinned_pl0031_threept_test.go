package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0031ThreePtStream finds a raw stream whose possession picks the 3pt path.
// It returns the stream, the index of the block-sum draw (the first draw after
// the picker returns 3pt), and the draw count. A stream whose first 3pt pick
// is overridden by the late-game forced foul is skipped. The returned stream
// holds 0 in the make roll's slot, a sure make, and the search keeps only a
// stream where a miss there would change the draw log.
func pl0031ThreePtStream(t *testing.T, run func(r *rng.RNG)) (values []int, blk, n int) {
	t.Helper()
	prev := pathObserver
	t.Cleanup(func() { pathObserver = prev })
	for seed := uint64(1); seed <= 2000; seed++ {
		src := rng.New(seed)
		values = make([]int, 4000)
		for i := range values {
			values[i] = src.Raw()
		}
		r, err := rng.NewReplay(values)
		if err != nil {
			t.Fatalf("seed %d: replay: %v", seed, err)
		}
		blk = -1
		pathObserver = func(code outcomeCode, _ bool) {
			if code == outcome3pt && blk < 0 {
				blk = len(r.Draws())
			}
		}
		run(r)
		pathObserver = prev
		d := r.Draws()
		if blk < 0 || blk+1 >= len(d) || d[blk].Caller != "sim.randInt" {
			continue
		}
		// Set the make roll's draw to 0 (a make) and to the top value (a
		// miss). Keep the stream only when the two runs log different
		// callers, so the make roll's draw decides the possession.
		made := append([]int(nil), values...)
		made[blk+1] = 0
		missed := append([]int(nil), values...)
		missed[blk+1] = rng.RawMax
		dm, dx := pl0031Run(t, run, made), pl0031Run(t, run, missed)
		if pl0031SameCallers(dm, dx) {
			continue
		}
		return made, blk, len(dm)
	}
	t.Fatal("no seed in 1..2000 reached a 3pt pick")
	return nil, 0, 0
}

// pl0031Run replays values through run and returns the draw log.
func pl0031Run(t *testing.T, run func(r *rng.RNG), values []int) []rng.Draw {
	t.Helper()
	r, err := rng.NewReplay(values)
	if err != nil {
		t.Fatalf("replay: %v", err)
	}
	run(r)
	return r.Draws()
}

// pl0031SameCallers reports whether two draw logs have the same length and the
// same caller at every index.
func pl0031SameCallers(a, b []rng.Draw) bool {
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		if a[i].Caller != b[i].Caller {
			return false
		}
	}
	return true
}

// TestTracePinnedPl0031ThreePtDrawSite pins the draw order around the block
// sum on the fast-break and half-court 3pt paths. For each path it finds a
// stream that picks a 3. Then, for every capture record, it puts the record's
// draw in the block-sum slot and replays. The block sum never reads its draw,
// so the possession keeps its path and its draw count. Each replay must log,
// in order: the picker's raw roll, its fallback randInt and its override-gate
// randInt, then the block sum as the capture's raw draw from sim.randInt
// (FUN_0047f5a0), then the make roll's randInt with the base stream's value.
// Every other draw must match the base stream's caller and value. The base
// stream's make roll is a sure make, so a make roll that read the block-sum
// slot would miss on a high capture draw and fail.
func TestTracePinnedPl0031ThreePtDrawSite(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0031.jsonl")
	for _, p := range pl0031Paths() {
		base, blk, n := pl0031ThreePtStream(t, p.run)
		if blk < 3 {
			t.Fatalf("%s: block-sum draw at %d leaves no room for the picker's three draws", p.name, blk)
		}
		baseDraws := pl0031Run(t, p.run, base)
		for i, rec := range c.Records {
			in, _, _, err := decodePl0031Record(rec.In, rec.Out)
			if err != nil {
				t.Fatalf("record %d: %v", i, err)
			}
			if len(in.Rand) != 1 {
				t.Fatalf("record %d: capture holds %d draws, want 1", i, len(in.Rand))
			}
			values := append([]int(nil), base...)
			values[blk] = in.Rand[0]
			r, err := rng.NewReplay(values)
			if err != nil {
				t.Fatalf("%s record %d: replay: %v", p.name, i, err)
			}
			p.run(r)
			d := r.Draws()
			if len(d) != n {
				t.Fatalf("%s record %d: took %d draws, base stream took %d", p.name, i, len(d), n)
			}
			want := []struct {
				caller, fn string
				v          int
			}{
				{"sim.selectOutcome", "FUN_005c6100", base[blk-3]},
				{"sim.randInt", "FUN_0047f5a0", base[blk-2]},
				{"sim.randInt", "FUN_0047f5a0", base[blk-1]},
				{"sim.randInt", "FUN_0047f5a0", in.Rand[0]},
				{"sim.randInt", "FUN_0047f5a0", base[blk+1]},
			}
			for j := range d {
				if j != blk && (d[j].Caller != baseDraws[j].Caller || d[j].Value != baseDraws[j].Value) {
					t.Fatalf("%s record %d: draw %d = %+v, base stream logged %+v", p.name, i, j, d[j], baseDraws[j])
				}
			}
			for k, w := range want {
				got := d[blk-3+k]
				if got.API != "raw" || got.Value != w.v || got.Caller != w.caller || DrawSites[got.Caller] != w.fn {
					t.Fatalf("%s record %d: draw %d = %+v, want raw %d from %s (%s)", p.name, i, blk-3+k, got, w.v, w.caller, w.fn)
				}
			}
		}
	}
}
