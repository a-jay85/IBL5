package sim

import (
	"encoding/json"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0034In is one capture input: the raw draws and, in lineup slot order, each
// defender's live energy, foul rate and foul-trouble flag.
type pl0034In struct {
	Rand        []int     `json:"rand"`
	Lineup      []int     `json:"lineup"`
	Energy      []float64 `json:"energy"`
	DefRating   []float64 `json:"def_rating"`
	FoulTrouble []int     `json:"foul_trouble"`
}

// pl0034Out is one capture output: the picked slot, each slot's fatigue, the
// running weight after each slot, and the scaled roll.
type pl0034Out struct {
	Ret     *int      `json:"ret"`
	Fatigue []float64 `json:"fatigue"`
	Prefix  []float64 `json:"prefix"`
	Roll    *float64  `json:"roll"`
}

// pl0034Record is one decoded record.
type pl0034Record struct {
	in  pl0034In
	out pl0034Out
}

// loadPl0034 decodes every record and checks its shape: two draws and five
// entries in every per-slot list.
func loadPl0034(t *testing.T) []pl0034Record {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0034.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	recs := make([]pl0034Record, len(c.Records))
	for i, rec := range c.Records {
		var r pl0034Record
		if err := json.Unmarshal(rec.In, &r.in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &r.out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if r.out.Ret == nil || r.out.Roll == nil {
			t.Fatalf("record %d: capture output lacks ret or roll", i)
		}
		if len(r.in.Rand) != 2 || len(r.in.Lineup) != 5 || len(r.in.Energy) != 5 ||
			len(r.in.DefRating) != 5 || len(r.in.FoulTrouble) != 5 ||
			len(r.out.Fatigue) != 5 || len(r.out.Prefix) != 5 {
			t.Fatalf("record %d: %d draws, %d/%d/%d/%d/%d/%d slot entries; want 2 draws and 5 per slot list",
				i, len(r.in.Rand), len(r.in.Lineup), len(r.in.Energy), len(r.in.DefRating),
				len(r.in.FoulTrouble), len(r.out.Fatigue), len(r.out.Prefix))
		}
		recs[i] = r
	}
	return recs
}

// inputs builds the defender-pick input for each lineup slot of r.
func (r pl0034Record) inputs() [5]foulDefenderInput {
	var in [5]foulDefenderInput
	for k := 0; k < 5; k++ {
		in[k] = foulDefenderInput{
			energy:      r.in.Energy[k],
			rate:        r.in.DefRating[k],
			foulTrouble: r.in.FoulTrouble[k] != 0,
		}
	}
	return in
}

// TestTracePinnedPl0034Pick replays every capture record through the defender
// pick and asserts exact equality with every output: each slot's fatigue, the
// running weight after each slot (which carries the 2/3 foul-trouble cut), the
// scaled roll, and the picked slot.
func TestTracePinnedPl0034Pick(t *testing.T) {
	recs := loadPl0034(t)
	trouble := 0
	for i, r := range recs {
		in := r.inputs()
		for k := 0; k < 5; k++ {
			if got := bucket3E88Initial(in[k].energy); got != r.out.Fatigue[k] {
				t.Errorf("record %d slot %d: fatigue %v, capture %v", i, k+1, got, r.out.Fatigue[k])
			}
			if in[k].foulTrouble {
				trouble++
			}
		}
		cum := foulDefenderWeights(in)
		for k := 0; k < 5; k++ {
			if cum[k+1] != r.out.Prefix[k] {
				t.Errorf("record %d slot %d: running weight %v, capture %v", i, k+1, cum[k+1], r.out.Prefix[k])
			}
		}
		if got := foulDefenderRoll(r.in.Rand[0], cum[5]); got != *r.out.Roll {
			t.Errorf("record %d: roll %v, capture %v", i, got, *r.out.Roll)
		}
		rr, err := rng.NewReplay(r.in.Rand)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if got := selectDefender(in, rr); got != *r.out.Ret {
			t.Errorf("record %d: pick %d, capture %d", i, got, *r.out.Ret)
		}
	}
	if trouble == 0 {
		t.Error("no record has a defender in foul trouble, so the 2/3 cut goes unchecked")
	}
}

// TestTracePinnedPl0034Draws checks that every capture record takes exactly
// its two captured raw draws in order: the scaled roll under the FUN_005c6100
// label, then the randInt(5) default under the FUN_0047f5a0 label.
func TestTracePinnedPl0034Draws(t *testing.T) {
	want := []struct {
		caller, label string
	}{{"sim.selectDefender", "FUN_005c6100"}, {"sim.randInt", "FUN_0047f5a0"}}
	for i, r := range loadPl0034(t) {
		rr, err := rng.NewReplay(r.in.Rand)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		selectDefender(r.inputs(), rr)
		draws := rr.Draws()
		if len(draws) != 2 {
			t.Fatalf("record %d: %d draws, want 2", i, len(draws))
		}
		for k, d := range draws {
			if d.API != "raw" || d.Value != r.in.Rand[k] || d.Caller != want[k].caller || DrawSites[d.Caller] != want[k].label {
				t.Errorf("record %d draw %d = %+v (label %q), want raw %d from %s (%s)",
					i, k, d, DrawSites[d.Caller], r.in.Rand[k], want[k].caller, want[k].label)
			}
		}
	}
}

// TestSelectDefenderNoBandTakesRandInt pins the default: a zero roll sits in
// no band, since each band is open at its low end, so the randInt(5) draw
// picks the slot.
func TestSelectDefenderNoBandTakesRandInt(t *testing.T) {
	in := [5]foulDefenderInput{{rate: 1}, {rate: 1}, {rate: 1}, {rate: 1}, {rate: 1}}
	raw := 20000 // randInt(5) = int(20000/32768 × 5) + 1 = 4
	r, err := rng.NewReplay([]int{0, raw})
	if err != nil {
		t.Fatal(err)
	}
	if got := selectDefender(in, r); got != 4 {
		t.Errorf("zero roll: pick %d, want the randInt slot 4", got)
	}
}

// TestSelectDefenderLastBandWins pins the scan with no break. A negative rate
// makes the running weight fall, so two bands can hold one roll; the later
// slot wins.
func TestSelectDefenderLastBandWins(t *testing.T) {
	in := [5]foulDefenderInput{{rate: 3}, {rate: -1}, {rate: 2}}
	// cum = 0, 3, 2, 4, 4, 4. A roll of 2.5 sits in (0, 3] and in (2, 4].
	raw := int(2.5 / 4 * (rng.RawMax + 1))
	r, err := rng.NewReplay([]int{raw, 0})
	if err != nil {
		t.Fatal(err)
	}
	if got := selectDefender(in, r); got != 3 {
		t.Errorf("overlapping bands: pick %d, want 3", got)
	}
}

// TestFoulDefenderWeightsFatigueAndTrouble pins the slot weight: energy at or
// above 0 leaves the rate whole, negative energy raises it by −energy/3000,
// and foul trouble cuts it to 2/3.
func TestFoulDefenderWeightsFatigueAndTrouble(t *testing.T) {
	for _, tc := range []struct {
		in   foulDefenderInput
		want float64
	}{
		{foulDefenderInput{energy: 500, rate: 3}, 3},
		{foulDefenderInput{energy: 0, rate: 3}, 3},
		{foulDefenderInput{energy: -300, rate: 3}, 3 * 1.1},
		{foulDefenderInput{energy: 500, rate: 3, foulTrouble: true}, 2},
	} {
		cum := foulDefenderWeights([5]foulDefenderInput{tc.in})
		if math.Abs(cum[5]-tc.want) > 1e-12 {
			t.Errorf("%+v: weight %v, want %v", tc.in, cum[5], tc.want)
		}
	}
}
