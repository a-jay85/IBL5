package sim

import (
	"encoding/json"
	"slices"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0051In is one capture input: the ball handler, their offense focus and
// offense intensity, the raw draws, and their four offense ratings (outside,
// drive, post, transition) before the call.
type pl0051In struct {
	PID       *int  `json:"pid_140"`
	Focus     *int  `json:"copy_d40"`
	Intensity *int  `json:"copy_d48"`
	Rand      []int `json:"rand"`
	Outside   *int  `json:"v1d4_before"`
	Drive     *int  `json:"v1dc_before"`
	Post      *int  `json:"v1e4_before"`
	Trans     *int  `json:"v1ec_before"`
}

// pl0051Out is the same four ratings after the call, how far each one moved,
// and the faces the intensity dice landed on.
type pl0051Out struct {
	Dice         []int `json:"int_draws"`
	Outside      *int  `json:"v1d4_after"`
	OutsideDelta *int  `json:"v1d4_delta"`
	Drive        *int  `json:"v1dc_after"`
	DriveDelta   *int  `json:"v1dc_delta"`
	Post         *int  `json:"v1e4_after"`
	PostDelta    *int  `json:"v1e4_delta"`
	Trans        *int  `json:"v1ec_after"`
	TransDelta   *int  `json:"v1ec_delta"`
}

// TestTracePinnedPl0051OffenseGamePlan replays every capture record through
// offenseGamePlan and asserts the four ratings, the dice, the draw count and
// each draw's caller label exactly. It also fails if the capture misses a focus or either side of the
// intensity rule, because that branch would then go untested.
func TestTracePinnedPl0051OffenseGamePlan(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0051.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	dieSizes := []int{intensityTransitionDie, intensityDie, intensityDie, intensityDie}
	focusSeen := map[int]int{}
	rolled, unrolled := 0, 0
	for i, rec := range c.Records {
		var in pl0051In
		var out pl0051Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		for _, p := range []*int{
			in.PID, in.Focus, in.Intensity, in.Outside, in.Drive, in.Post, in.Trans,
			out.Outside, out.Drive, out.Post, out.Trans,
			out.OutsideDelta, out.DriveDelta, out.PostDelta, out.TransDelta,
		} {
			if p == nil {
				t.Fatalf("record %d: a field the test reads is missing", i)
			}
		}
		if in.Rand == nil || out.Dice == nil {
			t.Fatalf("record %d: no rand or int_draws list", i)
		}
		focusSeen[*in.Focus]++
		if *in.Intensity < 0 {
			rolled++
		} else {
			unrolled++
		}

		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		p := bundle.Player{
			PID: *in.PID, DCOf: *in.Focus, DCOi: *in.Intensity,
			OO: *in.Outside, DriveOff: *in.Drive, PO: *in.Post, TransOff: *in.Trans,
		}
		got := offenseGamePlan(onCourt{Player: p}, r).Player

		want := p
		want.OO, want.DriveOff, want.PO, want.TransOff = *out.Outside, *out.Drive, *out.Post, *out.Trans
		if got != want {
			t.Errorf("record %d: OO DriveOff PO TransOff = %d %d %d %d, want %d %d %d %d", i,
				got.OO, got.DriveOff, got.PO, got.TransOff,
				want.OO, want.DriveOff, want.PO, want.TransOff)
		}
		gotDelta := [4]int{got.OO - p.OO, got.DriveOff - p.DriveOff, got.PO - p.PO, got.TransOff - p.TransOff}
		wantDelta := [4]int{*out.OutsideDelta, *out.DriveDelta, *out.PostDelta, *out.TransDelta}
		if gotDelta != wantDelta {
			t.Errorf("record %d: rating moves = %v, want %v", i, gotDelta, wantDelta)
		}

		draws := r.Draws()
		if len(draws) != len(in.Rand) {
			t.Errorf("record %d: took %d draws, capture holds %d", i, len(draws), len(in.Rand))
			continue
		}
		// The focus coin is the first draw. The rest are the intensity dice.
		// Each one must be a raw draw under the wrapper name JSB logs, or the
		// week replay stops here.
		for k, d := range draws {
			caller, label := "sim.focusCoin", "FUN_005c6100"
			if k > 0 {
				caller, label = "sim.randInt", "FUN_0047f5a0"
			}
			if d.Caller != caller || DrawSites[d.Caller] != label || d.API != "raw" {
				t.Errorf("record %d draw %d: %s draw by %s (%q), want a raw draw by %s (%q)", i, k,
					d.API, d.Caller, DrawSites[d.Caller], caller, label)
			}
		}
		dice := in.Rand[1:]
		if len(dice) > len(dieSizes) {
			t.Errorf("record %d: capture holds %d dice, want at most %d", i, len(dice), len(dieSizes))
			continue
		}
		faces := make([]int, len(dice))
		for k, raw := range dice {
			faces[k] = randIntFromRaw(raw, dieSizes[k])
		}
		if !slices.Equal(faces, out.Dice) {
			t.Errorf("record %d: dice = %v, want %v", i, faces, out.Dice)
		}
	}
	for _, f := range []int{focusOutside, focusDrive, focusPost} {
		if focusSeen[f] == 0 {
			t.Errorf("capture holds no handler with focus %d", f)
		}
	}
	if rolled == 0 || unrolled == 0 {
		t.Errorf("capture holds %d handlers with a negative intensity and %d without, want both", rolled, unrolled)
	}
}
