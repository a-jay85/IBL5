package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// TestTracePinnedPl0032MakeLine pins the make line to one point. For a shooter
// with no fatigue loss, a make value equal to the last roll goes in and a make
// value one below it stays out. The capture must hold at least one JSB shot on
// each side, so a later capture cannot drop the edge unseen. Every record
// must also sit on JSB's side of the line.
func TestTracePinnedPl0032MakeLine(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0032.jsonl")
	onLine, oneBelow := 0, 0
	for i, raw := range c.Records {
		rec, err := decodePl0032Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(rec.rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		row := rec.before
		if got := shotDecision(rec.shotValue, rec.span, rec.consistency, rec.dfc, &row, r); got != rec.made {
			t.Fatalf("record %d: made %v, capture %v", i, got, rec.made)
		}
		if rec.dfc < 0 {
			continue // fatigue below 1.0 moves the line
		}
		roll := randIntOf(rec.rand[len(rec.rand)-1], 1000)
		if want := rec.shotValue >= roll; rec.made != want {
			t.Fatalf("record %d: capture made %v with make value %d against roll %d", i, rec.made, rec.shotValue, roll)
		}
		switch rec.shotValue - roll {
		case 0:
			onLine++
		case -1:
			oneBelow++
		}
	}
	if onLine == 0 || oneBelow == 0 {
		t.Fatalf("capture holds %d shots on the make line and %d one below it, want at least 1 of each", onLine, oneBelow)
	}
}
