package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0025RebounderCaller is the capture caller id of the rebounder-pick roll.
// Its scale is the five-slot running-weight total.
const pl0025RebounderCaller = 5122037

// pl0025TeamRollCaller is the capture caller id of the rebound team pick's
// roll, scaled to 100.
const pl0025TeamRollCaller = 5121509

// pl0025RebounderPads stand in for the randInt(5) default the rebounder pick
// draws after its roll. That draw goes through FUN_0047f5a0, so pl-0025 does
// not log it and the replay pads it. The pads cover every randInt(5) result.
var pl0025RebounderPads = []int{0, 6554, 13108, 19661, 26215}

type pl0025RebounderIn struct {
	Caller int     `json:"caller"`
	Param  float64 `json:"param"`
	Rand   []int   `json:"rand"`
}

type pl0025RebounderOut struct {
	Value float64 `json:"value"`
}

// TestTracePinnedPl0025Rebounder holds every capture record to one raw draw
// whose scaled value equals the capture's out.value. Each rebounder-pick record must follow a team
// roll scaled to 100 with no other FUN_005c6100 draw between them. Each one
// then replays through rebounderSlot over bands whose total is the captured
// scale. The port must draw the roll raw, scale it by raw × 1/32768 × total,
// draw the randInt(5) default next and keep the last band that holds the roll.
func TestTracePinnedPl0025Rebounder(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0025.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	var picks, defaults int
	prevCaller, prevParam := 0, 0.0
	for i, rec := range c.Records {
		var in pl0025RebounderIn
		var out pl0025RebounderOut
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
		if raw := r.Raw(); raw != in.Rand[0] {
			t.Fatalf("record %d: raw draw %d, input rand %d", i, raw, in.Rand[0])
		}
		if got := pl0025Scaled(pl0025In{Param: in.Param, Rand: in.Rand}); got != out.Value {
			t.Fatalf("record %d: scaled draw %v, capture value %v", i, got, out.Value)
		}
		pc, pp := prevCaller, prevParam
		prevCaller, prevParam = in.Caller, in.Param
		if in.Caller != pl0025RebounderCaller {
			continue
		}
		picks++
		if pc != pl0025TeamRollCaller || pp != 100 {
			t.Fatalf("record %d: rebounder roll follows caller %d scale %v, want the team roll scaled to 100", i, pc, pp)
		}

		total := in.Param
		cum := [6]float64{0, total * 0.1, total * 0.3, total * 0.5, total * 0.8, total}
		roll := float64(in.Rand[0]) * (1.0 / (rng.RawMax + 1)) * total
		pad := pl0025RebounderPads[picks%len(pl0025RebounderPads)]
		want := int(float64(pad)*(1.0/(rng.RawMax+1))*5) + 1
		banded := false
		for s := 1; s <= 5; s++ {
			if roll <= cum[s] && cum[s-1] < roll {
				want = s
				banded = true
			}
		}
		if !banded {
			defaults++
		}

		rp, err := rng.NewReplay([]int{in.Rand[0], pad})
		if err != nil {
			t.Fatalf("record %d: pick replay: %v", i, err)
		}
		if got := rebounderSlot(cum, rp).slot; got != want {
			t.Fatalf("record %d: rebounderSlot(total %v, raw %d) = %d, want %d", i, total, in.Rand[0], got, want)
		}
		d := rp.Draws()
		if len(d) != 2 {
			t.Fatalf("record %d: rebounderSlot made draws %v, want 2", i, d)
		}
		if d[0].API != "raw" || d[0].Value != in.Rand[0] || DrawSites[d[0].Caller] != "FUN_005c6100" {
			t.Fatalf("record %d: roll draw %+v, want raw %d labeled FUN_005c6100", i, d[0], in.Rand[0])
		}
		if d[1].API != "raw" || d[1].Value != pad || DrawSites[d[1].Caller] != "FUN_0047f5a0" {
			t.Fatalf("record %d: default draw %+v, want raw %d labeled FUN_0047f5a0", i, d[1], pad)
		}
	}
	if picks == 0 {
		t.Fatal("capture holds no rebounder-pick records")
	}
	t.Logf("%d records, %d rebounder picks, %d took the randInt default", len(c.Records), picks, defaults)
}

// TestRebounderSlotBands pins the band scan: a roll on a band's top edge picks
// that band, a zero roll and a zero total fall to the randInt default, and an
// empty band in the middle is skipped.
func TestRebounderSlotBands(t *testing.T) {
	cum := [6]float64{0, 8, 8, 16, 24, 32}
	cases := []struct {
		name     string
		cum      [6]float64
		raw, pad int
		want     int
	}{
		{"zero roll takes the default", cum, 0, 13108, 3},
		{"top edge of slot 1", cum, 8192, 0, 1},
		{"just above slot 1 skips empty slot 2", cum, 8193, 0, 3},
		{"top edge of slot 4", cum, 24576, 0, 4},
		{"last band", cum, rng.RawMax, 0, 5},
		{"zero total takes the default", [6]float64{}, 20000, rng.RawMax, 5},
	}
	for _, tc := range cases {
		r, err := rng.NewReplay([]int{tc.raw, tc.pad})
		if err != nil {
			t.Fatalf("%s: replay: %v", tc.name, err)
		}
		if got := rebounderSlot(tc.cum, r).slot; got != tc.want {
			t.Errorf("%s: rebounderSlot = %d, want %d", tc.name, got, tc.want)
		}
		if d := r.Draws(); len(d) != 2 {
			t.Errorf("%s: draws %v, want 2", tc.name, d)
		}
	}
}

// TestSelectRebounderShortLineup pins the short-lineup path: both draws still
// happen, a pick on an empty slot credits the first on-court player, and a
// pick on a filled slot credits that slot's player.
func TestSelectRebounderShortLineup(t *testing.T) {
	tm := &teamState{players: []onCourt{
		oc(slotPG, bundle.Player{PID: 1, DRB: 10}),
		oc(slotC, bundle.Player{PID: 2, DRB: 30}),
	}}
	// Total 40: slot 1 holds (0, 10], slot 5 holds (10, 40].
	cases := []struct {
		raw, pad, wantPID int
	}{
		{8192, 0, 1},       // roll 10, top of slot 1
		{8193, 0, 2},       // roll just above 10, slot 5
		{0, 13108, 1},      // zero roll, default slot 3 is empty
		{0, rng.RawMax, 2}, // zero roll, default slot 5
	}
	for _, tc := range cases {
		r, err := rng.NewReplay([]int{tc.raw, tc.pad})
		if err != nil {
			t.Fatalf("raw %d: replay: %v", tc.raw, err)
		}
		if got := selectRebounder(tm, false, r); got.PID != tc.wantPID {
			t.Errorf("raw %d pad %d: PID %d, want %d", tc.raw, tc.pad, got.PID, tc.wantPID)
		}
		if d := r.Draws(); len(d) != 2 {
			t.Errorf("raw %d: draws %v, want 2", tc.raw, d)
		}
	}
}

// TestReboundWeightsEnergyClamp pins the per-slot weight: rating × the
// bucket3E88Initial clamp, so energy at or above 0 keeps the full rating and
// negative energy cuts it.
func TestReboundWeightsEnergyClamp(t *testing.T) {
	fresh := oc(slotPG, bundle.Player{PID: 1, ORB: 6, DRB: 9})
	tired := oc(slotSG, bundle.Player{PID: 2, ORB: 6, DRB: 9})
	tired.energy = -300
	tm := &teamState{players: []onCourt{fresh, tired}}
	cum := reboundWeights(tm, true)
	wantTired := 6 * bucket3E88Initial(-300)
	if cum[1] != 6 || cum[2] != 6+wantTired || cum[5] != cum[2] {
		t.Fatalf("offensive cum = %v, want slot 1 = 6, slot 2 = 6 + %v", cum, wantTired)
	}
	if wantTired >= 6 {
		t.Fatalf("negative energy weight %v, want under the rating 6", wantTired)
	}
	if def := reboundWeights(tm, false); def[1] != 9 {
		t.Fatalf("defensive slot 1 weight %v, want the DRB rating 9", def[1])
	}
}
