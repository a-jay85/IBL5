package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0021In is one capture input: the ball handler's slot, the routine's
// seventh argument, the three play-type ints before the call, the ten per-slot
// usage-dominance flags (slot 1 first), the ten lineup PIDs and each lineup
// player's NonMatchedTerm in the same order, and the raw draws.
type pl0021In struct {
	Slot   *int      `json:"slot"`
	P7     *int      `json:"p7"`
	OO     *int      `json:"oo"`
	DO     *int      `json:"do_"`
	PO     *int      `json:"po"`
	Flags  []int     `json:"flags"`
	Lineup []int     `json:"lineup"`
	D350   []float64 `json:"d350"`
	Rand   []int     `json:"rand"`
}

// pl0021Out is one capture output: the accumulator and the three play-type
// ints after the call.
type pl0021Out struct {
	Acc *float64 `json:"acc_33f0"`
	OO  *int     `json:"oo"`
	DO  *int     `json:"do_"`
	PO  *int     `json:"po"`
}

// decodePl0021Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0021Record(inRaw, outRaw json.RawMessage) (pl0021In, pl0021Out, error) {
	var in pl0021In
	var out pl0021Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case in.Slot == nil || in.P7 == nil || in.OO == nil || in.DO == nil || in.PO == nil:
		return in, out, errors.New("capture in lacks slot, p7, oo, do_ or po; port blocked")
	case *in.Slot < 1 || *in.Slot > 10:
		return in, out, fmt.Errorf("capture slot %d is outside 1..10; port blocked", *in.Slot)
	case len(in.Flags) != 10 || len(in.Lineup) != 10 || len(in.D350) != 10:
		return in, out, fmt.Errorf("capture in carries %d flags, %d lineup and %d d350 values, want 10 each; port blocked",
			len(in.Flags), len(in.Lineup), len(in.D350))
	case in.Rand == nil:
		return in, out, errors.New("capture in lacks rand; port blocked")
	case out.Acc == nil || out.OO == nil || out.DO == nil || out.PO == nil:
		return in, out, errors.New("capture out lacks acc_33f0, oo, do_ or po; port blocked")
	}
	return in, out, nil
}

// TestTracePinnedPl0021UsageDominanceAdjust replays every capture record
// through usageDominanceAdjust and asserts that the accumulator equals the
// capture bit for bit and that oo, do and po equal the capture exactly. The
// routine draws nothing, so every record must carry an empty rand list. Every
// flag must be 0 or ballHandlerFlagValue, the only values the port handles; the
// seventh argument (p7) is then inert, so the test reads it only to check it is
// present.
func TestTracePinnedPl0021UsageDominanceAdjust(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0021.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	var fired int
	for i, rec := range c.Records {
		in, out, err := decodePl0021Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if len(in.Rand) != 0 {
			t.Fatalf("record %d: capture holds %d draws, the routine takes none", i, len(in.Rand))
		}
		var flags [ballHandlerFlagCount]int
		for k, f := range in.Flags {
			if f != 0 && f != ballHandlerFlagValue {
				t.Fatalf("record %d: flag for slot %d is %d, want 0 or %d", i, k+1, f, ballHandlerFlagValue)
			}
			flags[k+1] = f
		}
		var terms [2][6]float64
		for k, v := range in.D350 {
			terms[k/5][k%5+1] = v
		}

		acc, oo, do, po := usageDominanceAdjust(*in.Slot, flags, terms, *in.OO, *in.DO, *in.PO)
		if acc != *out.Acc {
			t.Fatalf("record %d: acc = %v, capture %v", i, acc, *out.Acc)
		}
		if oo != *out.OO || do != *out.DO || po != *out.PO {
			t.Fatalf("record %d: oo/do/po = %d/%d/%d, capture %d/%d/%d", i, oo, do, po, *out.OO, *out.DO, *out.PO)
		}
		if acc != 0 || oo != *in.OO {
			fired++
		}
	}
	if fired == 0 {
		t.Fatal("no record moves an output; the capture cannot pin the port")
	}
}
