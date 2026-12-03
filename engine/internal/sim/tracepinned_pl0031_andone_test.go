package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0031Path runs one possession on a replay stream. Each call builds fresh
// teams, so every run starts from the same state.
type pl0031Path struct {
	name string
	run  func(r *rng.RNG)
}

func pl0031Paths() []pl0031Path {
	return []pl0031Path{
		{"fast break", func(r *rng.RNG) {
			offense, defense := twoTeams()
			gs := &gameState{rng: r, period: 1, clock: 500}
			gs.runTransitionPossession(offense, defense, 0, offense.players[0])
		}},
		{"half court", func(r *rng.RNG) {
			offense, defense := twoTeams()
			gs := &gameState{rng: r, period: 1, clock: 500}
			possession(gs, offense, defense, 0, possNormal)
		}},
	}
}

// pl0031MadeTwoStream finds a raw stream whose possession makes a 2 and so
// reaches the and-one roll. It returns the stream, the index of the block-sum
// draw (the draw right after the last outcome roll before the and-one roll),
// the index of the and-one roll, and the draw count.
func pl0031MadeTwoStream(t *testing.T, run func(r *rng.RNG)) (values []int, blk, andOne, n int) {
	t.Helper()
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
		run(r)
		d := r.Draws()
		andOne = -1
		for i := range d {
			if d[i].Caller == "sim.andOneMadeTwoRoll" {
				andOne = i
				break
			}
		}
		if andOne < 0 {
			continue
		}
		blk = -1
		for i := andOne - 1; i > 0; i-- {
			if d[i-1].Caller == "sim.selectOutcome" {
				blk = i
				break
			}
		}
		if blk < 0 {
			t.Fatalf("seed %d: no outcome roll before the and-one roll", seed)
		}
		return values, blk, andOne, len(d)
	}
	t.Fatal("no seed in 1..2000 reached a made 2")
	return nil, 0, 0, 0
}

// TestTracePinnedPl0031AndOneDrawSite pins the draw order and labels around
// the block sum on the fast-break and half-court 2pt paths. For each path it
// finds a stream that makes a 2. Then, for every capture record, it puts the
// record's draw in the block-sum slot and replays. The block sum never reads
// its draw, so the possession keeps its path. Each replay must log the block
// sum as the capture's raw draw from sim.randInt (FUN_0047f5a0), then the
// and-one roll as a raw draw from sim.andOneMadeTwoRoll (FUN_005c6100), and
// no draw may come straight from the possession functions, whose DrawSites
// label is empty.
func TestTracePinnedPl0031AndOneDrawSite(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0031.jsonl")
	for _, p := range pl0031Paths() {
		base, blk, andOne, n := pl0031MadeTwoStream(t, p.run)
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
			if got := d[blk]; got.API != "raw" || got.Value != in.Rand[0] || got.Caller != "sim.randInt" || DrawSites[got.Caller] != "FUN_0047f5a0" {
				t.Fatalf("%s record %d: block-sum draw = %+v, want raw %d from sim.randInt (FUN_0047f5a0)", p.name, i, got, in.Rand[0])
			}
			if got := d[andOne]; got.API != "raw" || got.Value != base[andOne] || got.Caller != "sim.andOneMadeTwoRoll" || DrawSites[got.Caller] != "FUN_005c6100" {
				t.Fatalf("%s record %d: and-one draw = %+v, want raw %d from sim.andOneMadeTwoRoll (FUN_005c6100)", p.name, i, got, base[andOne])
			}
			for j, dr := range d {
				if dr.Caller == "sim.(*gameState).runTransitionPossession" || dr.Caller == "sim.possession" {
					t.Fatalf("%s record %d: draw %d comes straight from %s", p.name, i, j, dr.Caller)
				}
			}
		}
	}
}

// TestAndOneMadeTwoRollScalesRaw pins the and-one roll's scaling: raw ×
// 1/32768 must sit strictly below the 0.05 cut. 1638/32768 is just under it
// and 1639/32768 is just over.
func TestAndOneMadeTwoRollScalesRaw(t *testing.T) {
	for _, tc := range []struct {
		raw  int
		want bool
	}{{0, true}, {1638, true}, {1639, false}, {rng.RawMax, false}} {
		r, err := rng.NewReplay([]int{tc.raw})
		if err != nil {
			t.Fatal(err)
		}
		if got := andOneMadeTwoRoll(r); got != tc.want {
			t.Errorf("raw %d: fires %v, want %v", tc.raw, got, tc.want)
		}
	}
}
