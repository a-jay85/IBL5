package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0015Slot is one defender in a pl-0015 capture input, in lineup order.
type pl0015Slot struct {
	Slot int      `json:"slot"`
	PID  *int     `json:"pid"`
	I24  *int     `json:"i24"`
	D60  *int     `json:"i_d60"`
	D88  *float64 `json:"d_d88"`
	D80  *int     `json:"i_d80"`
	DA8  *float64 `json:"d_da8"`
	DE8  *float64 `json:"d_de8"`
}

// pl0015In is one capture input: the five defenders, the shot type (side 1 is
// a missed three), the cap base, the raw draws, and the routine's working
// values (default slot, factor, weights, both running sums and their totals).
type pl0015In struct {
	Rand        []int              `json:"rand"`
	ReadErrors  []json.RawMessage  `json:"read_errors"`
	Slots       []pl0015Slot       `json:"slots"`
	Side        *int               `json:"side"`
	ShotD       *float64           `json:"shot_d"`
	DefaultSlot *int               `json:"default_slot"`
	Factor      *float64           `json:"factor"`
	Weights     []float64          `json:"weights"`
	Cum1        []float64          `json:"cum1"`
	Cum2        []float64          `json:"cum2"`
	RollTotal   *float64           `json:"roll_total"`
	Probability *float64           `json:"probability"`
	Consts      map[string]float64 `json:"consts"`
}

// pl0015Out is one capture output: the routine's return (0 = no block, else
// the blocker's slot), the derived block flag, slot and player id.
type pl0015Out struct {
	Ret         *int  `json:"ret"`
	Blocked     *bool `json:"blocked"`
	BlockerSlot *int  `json:"blocker_slot"`
	BlockerPID  *int  `json:"blocker_pid"`
}

// decodePl0015Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0015Record(inRaw, outRaw json.RawMessage) (pl0015In, pl0015Out, error) {
	var in pl0015In
	var out pl0015Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.ReadErrors) != 0:
		return in, out, fmt.Errorf("capture in carries %d read errors; port blocked", len(in.ReadErrors))
	case len(in.Rand) != 2:
		return in, out, fmt.Errorf("capture in carries %d rand draws, want 2; port blocked", len(in.Rand))
	case len(in.Slots) != 5:
		return in, out, fmt.Errorf("capture in carries %d slots, want 5; port blocked", len(in.Slots))
	case in.Side == nil || in.ShotD == nil || in.DefaultSlot == nil || in.Factor == nil:
		return in, out, errors.New("capture in lacks side, shot_d, default_slot or factor; port blocked")
	case len(in.Weights) != 5 || len(in.Cum1) != 6 || len(in.Cum2) != 6:
		return in, out, errors.New("capture in lacks 5 weights or 6-entry cum1/cum2; port blocked")
	case in.RollTotal == nil || in.Probability == nil:
		return in, out, errors.New("capture in lacks roll_total or probability; port blocked")
	case out.Ret == nil || out.Blocked == nil || out.BlockerSlot == nil:
		return in, out, errors.New("capture out lacks ret, blocked or blocker_slot; port blocked")
	}
	if *in.Side != 0 && *in.Side != 1 {
		return in, out, fmt.Errorf("capture side %d is not 0 or 1; port blocked", *in.Side)
	}
	for k, s := range in.Slots {
		if s.Slot != k+1 || s.PID == nil || s.I24 == nil || s.D60 == nil || s.D88 == nil || s.D80 == nil || s.DA8 == nil || s.DE8 == nil {
			return in, out, fmt.Errorf("capture slot %d is out of order or lacks a field; port blocked", k+1)
		}
	}
	return in, out, nil
}

// pl0015Inputs maps a capture's five slots onto blockPick's inputs.
func pl0015Inputs(in pl0015In) [5]blockSlotInput {
	var slots [5]blockSlotInput
	for k, s := range in.Slots {
		slots[k] = blockSlotInput{
			energy: float64(*s.I24), de8: *s.DE8,
			d60: *s.D60, d88: *s.D88,
			d80: *s.D80, da8: *s.DA8,
		}
	}
	return slots
}

// TestTracePinnedPl0015BlockPick replays every capture record through
// blockPick with the record's raw draws as the RNG stream. Per record it
// asserts exact equality on the default slot, the shot-type factor, the five
// weights (the steps of the capped sum), both running sums, the roll total, the block share, the
// return, and the blocker's slot and player id. It also asserts the port takes
// exactly the two captured raw draws, from sim.randInt then sim.blockRollDraw.
func TestTracePinnedPl0015BlockPick(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0015.jsonl")
	blocks, threes, capped := 0, 0, 0
	for i, rec := range c.Records {
		in, out, err := decodePl0015Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		three := *in.Side == 1
		if three {
			threes++
		}
		capBase := *in.ShotD
		res := blockPick(pl0015Inputs(in), three, capBase, r)

		if res.defaultSlot != *in.DefaultSlot {
			t.Fatalf("record %d: default slot %d, capture %d", i, res.defaultSlot, *in.DefaultSlot)
		}
		scaled := float64(capBase * blockDirectionMod)
		if !three {
			scaled = capBase - scaled
		}
		if f := scaled / capBase; f != *in.Factor {
			t.Fatalf("record %d: factor %v, capture %v", i, f, *in.Factor)
		}
		prev := 0.0
		for k := range res.weights {
			// The capture's weights are the steps of the capped running sum.
			if w := res.cum1[k] - prev; w != in.Weights[k] {
				t.Fatalf("record %d: weight %d = %v, capture %v", i, k+1, w, in.Weights[k])
			}
			prev = res.cum1[k]
			if res.cum1[k] != in.Cum1[k+1] {
				t.Fatalf("record %d: cum1[%d] = %v, capture %v", i, k+1, res.cum1[k], in.Cum1[k+1])
			}
			if res.cum2[k] != in.Cum2[k+1] {
				t.Fatalf("record %d: cum2[%d] = %v, capture %v", i, k+1, res.cum2[k], in.Cum2[k+1])
			}
		}
		if in.Cum1[0] != 0 || in.Cum2[0] != 0 {
			t.Fatalf("record %d: running sums start at %v/%v, want 0", i, in.Cum1[0], in.Cum2[0])
		}
		if _, _, c := cappedRunningSum(res.weights, capBase*defQualityCapMultiplier); c {
			capped++
		}
		if res.cum2[4] != *in.RollTotal {
			t.Fatalf("record %d: roll total %v, capture %v", i, res.cum2[4], *in.RollTotal)
		}
		if p := res.cum1[4] / res.cum2[4]; p != *in.Probability {
			t.Fatalf("record %d: block share %v, capture %v", i, p, *in.Probability)
		}

		if res.slot != *out.Ret {
			t.Fatalf("record %d: slot %d, capture ret %d (roll %v, cum1 %v)", i, res.slot, *out.Ret, res.roll, res.cum1)
		}
		if (res.slot != 0) != *out.Blocked || res.slot != *out.BlockerSlot {
			t.Fatalf("record %d: slot %d, capture blocked %v blocker_slot %d", i, res.slot, *out.Blocked, *out.BlockerSlot)
		}
		if res.slot == 0 {
			if out.BlockerPID != nil {
				t.Fatalf("record %d: no block, capture blocker_pid %d", i, *out.BlockerPID)
			}
		} else {
			blocks++
			if out.BlockerPID == nil || *out.BlockerPID != *in.Slots[res.slot-1].PID {
				t.Fatalf("record %d: blocker slot %d pid %d, capture blocker_pid %v", i, res.slot, *in.Slots[res.slot-1].PID, out.BlockerPID)
			}
		}

		d := r.Draws()
		callers := []string{"sim.randInt", "sim.blockRollDraw"}
		if len(d) != len(callers) {
			t.Fatalf("record %d: took %d draws, want %d", i, len(d), len(callers))
		}
		for j, caller := range callers {
			if d[j].API != "raw" || d[j].Value != in.Rand[j] || d[j].Caller != caller {
				t.Fatalf("record %d: draw %d = %+v, want raw %d from %s", i, j, d[j], in.Rand[j], caller)
			}
		}
	}
	if blocks == 0 || blocks == len(c.Records) || threes == 0 || threes == len(c.Records) || capped == 0 {
		t.Fatalf("capture holds %d blocks, %d threes and %d capped records over %d, want a mix of each", blocks, threes, capped, len(c.Records))
	}
	t.Logf("pinned %d capture records (%d blocks, %d threes, %d capped)", len(c.Records), blocks, threes, capped)
}

// TestTracePinnedPl0015Consts pins the constants the capture read from the
// binary to the engine's named constants.
func TestTracePinnedPl0015Consts(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0015.jsonl")
	want := map[string]float64{
		"0066d310": blockDirectionMod,
		"0066d3a8": dat66d3a8,
		"00669f40": dat669f40,
		"00669e80": dat669e80,
		"00669ed8": dat669ed8,
		"00669ac0": defQualityCapMultiplier,
		"0066be10": dat66be10,
	}
	for i, rec := range c.Records {
		in, _, err := decodePl0015Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if len(in.Consts) != len(want) {
			t.Fatalf("record %d: capture carries %d consts, want %d", i, len(in.Consts), len(want))
		}
		for k, v := range want {
			if got, ok := in.Consts[k]; !ok || got != v {
				t.Fatalf("record %d: const %s = %v (present %v), engine %v", i, k, got, ok, v)
			}
		}
	}
}

func TestPl0015DecodeRejectsMissingFields(t *testing.T) {
	const slot = `{"slot":%d,"pid":1,"i24":1,"i_d60":1,"d_d88":1,"i_d80":1,"d_da8":1,"d_de8":1}`
	slots := ""
	for k := 1; k <= 5; k++ {
		if k > 1 {
			slots += ","
		}
		slots += fmt.Sprintf(slot, k)
	}
	full := `{"rand":[1,2],"read_errors":[],"slots":[` + slots + `],"side":0,"shot_d":1,"default_slot":1,"factor":0.96,` +
		`"weights":[0,0,0,0,0],"cum1":[0,0,0,0,0,0],"cum2":[0,0,0,0,0,0],"roll_total":0,"probability":0}`
	const fullOut = `{"ret":0,"blocked":false,"blocker_slot":0,"blocker_pid":null}`
	if _, _, err := decodePl0015Record(json.RawMessage(full), json.RawMessage(fullOut)); err != nil {
		t.Fatalf("full record rejected: %v", err)
	}
	cases := []struct{ name, in, out string }{
		{"one draw", `{"rand":[1]}`, fullOut},
		{"read error", `{"read_errors":["x"],"rand":[1,2]}`, fullOut},
		{"no out", full, `{}`},
		{"bad side", full[:len(full)-1] + `,"side":2}`, fullOut},
	}
	for _, tc := range cases {
		if _, _, err := decodePl0015Record(json.RawMessage(tc.in), json.RawMessage(tc.out)); err == nil {
			t.Errorf("%s: decode accepted a thin record", tc.name)
		}
	}
}
