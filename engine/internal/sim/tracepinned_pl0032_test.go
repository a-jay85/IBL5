package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0032In is one capture input: the raw draws, the routine's arguments, the
// shooter's fields it reads, and the shooter's variety row before and after.
// Args holds the stack words in order; index 2 is the shot value and index 3
// the window span.
type pl0032In struct {
	Rand         []int  `json:"rand"`
	Args         []int  `json:"args"`
	ShotValue    *int   `json:"p2_double"`
	DFC          *int   `json:"plr_dfc"`
	Consistency  *int   `json:"plr_consistency_1f4"`
	WindowBefore []byte `json:"window_before"`
	WindowAfter  []byte `json:"window_after"`
}

// pl0032Out is one capture output. Only the low byte of Ret is the make flag;
// the upper bytes are leftover compare flags.
type pl0032Out struct {
	Ret *int `json:"ret"`
}

// pl0032Record is one decoded record in the form the port and the asserts use.
type pl0032Record struct {
	rand             []int
	shotValue, span  int
	consistency, dfc int
	before, after    shotVarietyRow
	made             bool
}

// decodePl0032Record decodes one record and fails loudly when a field the
// port reads or the test asserts is missing.
func decodePl0032Record(inRaw, outRaw json.RawMessage) (pl0032Record, error) {
	var in pl0032In
	var out pl0032Out
	var rec pl0032Record
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return rec, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return rec, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) == 0:
		return rec, errors.New("capture in carries no rand draw; port blocked")
	case len(in.Args) < 4:
		return rec, fmt.Errorf("capture in carries %d args, want at least 4; port blocked", len(in.Args))
	case in.ShotValue == nil:
		return rec, errors.New("capture in carries no p2_double; port blocked")
	case *in.ShotValue != in.Args[2]:
		return rec, fmt.Errorf("capture p2_double %d differs from args[2] %d", *in.ShotValue, in.Args[2])
	case in.DFC == nil:
		return rec, errors.New("capture in carries no plr_dfc; port blocked")
	case in.Consistency == nil:
		return rec, errors.New("capture in carries no plr_consistency_1f4; port blocked")
	case len(in.WindowBefore) != shotVarietyRowLen || len(in.WindowAfter) != shotVarietyRowLen:
		return rec, fmt.Errorf("capture windows hold %d/%d bytes, want %d; port blocked",
			len(in.WindowBefore), len(in.WindowAfter), shotVarietyRowLen)
	case out.Ret == nil:
		return rec, errors.New("capture out carries no ret; port blocked")
	}
	low := *out.Ret & 0xFF
	if low != 0 && low != 1 {
		return rec, fmt.Errorf("capture ret low byte %d is not a make flag", low)
	}
	rec.rand = in.Rand
	rec.shotValue = *in.ShotValue
	rec.span = in.Args[3]
	rec.consistency = *in.Consistency
	rec.dfc = *in.DFC
	copy(rec.before[:], in.WindowBefore)
	copy(rec.after[:], in.WindowAfter)
	rec.made = low == 1
	return rec, nil
}

// pl0032WindowFull reports whether every bucket in the record's window is
// non-zero, the condition that resets the window before the roll.
func pl0032WindowFull(rec pl0032Record) bool {
	top := (5-rec.consistency)/2*rec.span - 1
	if top < 3 {
		top = 3
	}
	for i := 0; i <= top; i++ {
		if rec.before[i] == 0 {
			return false
		}
	}
	return true
}

// TestTracePinnedPl0032ShotDecision replays every capture record through
// shotDecision. Per record it asserts exact equality on every raw draw
// (count and value, including redraws), all 100 bytes of the shooter's
// variety row after the call, and the make flag.
func TestTracePinnedPl0032ShotDecision(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0032.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	resets, redraws := 0, 0
	for i, raw := range c.Records {
		rec, err := decodePl0032Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(rec.rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		if pl0032WindowFull(rec) {
			resets++
		}
		if len(rec.rand) > 1 {
			redraws++
		}
		row := rec.before
		made := shotDecision(rec.shotValue, rec.span, rec.consistency, rec.dfc, &row, r)

		d := r.Draws()
		if len(d) != len(rec.rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(rec.rand))
		}
		for j := range d {
			if d[j].Value != rec.rand[j] || d[j].API != "raw" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d", i, j, d[j], rec.rand[j])
			}
		}
		if row != rec.after {
			t.Fatalf("record %d: row after = %v, capture %v", i, row, rec.after)
		}
		if made != rec.made {
			t.Fatalf("record %d: made %v, capture %v", i, made, rec.made)
		}
	}
	if resets == 0 {
		t.Fatal("no capture record hits the window reset")
	}
	if redraws == 0 {
		t.Fatal("no capture record redraws")
	}
	t.Logf("pinned %d capture records (%d resets, %d with redraws)", len(c.Records), resets, redraws)
}

// TestShotDecisionFatigueBelowOne covers a negative dfc, which no capture
// record carries: fatigue drops below 1.0 and turns a make into a miss.
func TestShotDecisionFatigueBelowOne(t *testing.T) {
	// One raw draw of 16384 gives randInt(1000) = 501.
	const draw = 16384
	for _, tc := range []struct {
		dfc  int
		made bool
	}{
		{dfc: 0, made: true},     // fatigue 1.0: 510 ≥ 501
		{dfc: -300, made: false}, // fatigue 0.9: 459 < 501
	} {
		r, err := rng.NewReplay([]int{draw})
		if err != nil {
			t.Fatal(err)
		}
		var row shotVarietyRow
		if got := shotDecision(510, 40, 2, tc.dfc, &row, r); got != tc.made {
			t.Errorf("dfc %d: made %v, want %v", tc.dfc, got, tc.made)
		}
	}
}

// TestShotDecisionResetKeepsBytesAboveWindow covers the reset width: a full
// window clears only its own buckets.
func TestShotDecisionResetKeepsBytesAboveWindow(t *testing.T) {
	var row shotVarietyRow
	for i := 0; i <= 3; i++ { // span 1, consistency 3: top = 0, raised to 3
		row[i] = 1
	}
	row[50] = 1
	r, err := rng.NewReplay([]int{0})
	if err != nil {
		t.Fatal(err)
	}
	shotDecision(500, 1, 3, 0, &row, r)
	want := shotVarietyRow{}
	want[0] = 1
	want[50] = 1
	if row != want {
		t.Fatalf("row = %v, want %v", row, want)
	}
}
