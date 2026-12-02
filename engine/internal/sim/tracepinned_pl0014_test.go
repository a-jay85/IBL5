package sim

import (
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0014Player is one on-court player the steal roll reads: live energy, the
// steal rate and the turnover rate.
type pl0014Player struct {
	Energy *int     `json:"energy"`
	Stl    *float64 `json:"stl"`
	Tov    *float64 `json:"tov"`
}

// pl0014In is one capture input. Args carries the cap operand as a float64
// split over args[3] (low word) and args[4] (high word). Players holds the
// defense in slots 1-5, then the offense in slots 1-5. Rolls[0].Range is the
// offense's turnover pool, the roll's range.
type pl0014In struct {
	Args    []int64        `json:"args"`
	Rand    []int          `json:"rand"`
	Players []pl0014Player `json:"players"`
	Rolls   []struct {
		Range *float64 `json:"range"`
	} `json:"rolls"`
}

// pl0014Out is one capture output: 0 for no steal, else the stealer's slot.
type pl0014Out struct {
	Ret *int `json:"ret"`
}

// decodePl0014Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0014Record(inRaw, outRaw json.RawMessage) (pl0014In, pl0014Out, error) {
	var in pl0014In
	var out pl0014Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) != 1:
		return in, out, fmt.Errorf("capture in carries %d rand draws, want 1; port blocked", len(in.Rand))
	case len(in.Args) < 5:
		return in, out, fmt.Errorf("capture in carries %d args, want at least 5; port blocked", len(in.Args))
	case len(in.Players) != 10:
		return in, out, fmt.Errorf("capture in carries %d players, want 10; port blocked", len(in.Players))
	case len(in.Rolls) != 1 || in.Rolls[0].Range == nil:
		return in, out, errors.New("capture in carries no roll range; port blocked")
	case out.Ret == nil:
		return in, out, errors.New("capture out carries no ret; port blocked")
	}
	for k, p := range in.Players {
		if p.Energy == nil || p.Stl == nil || p.Tov == nil {
			return in, out, fmt.Errorf("capture player %d lacks energy, stl or tov; port blocked", k)
		}
	}
	return in, out, nil
}

// pl0014Param rebuilds the cap operand from its two stack words.
func pl0014Param(args []int64) float64 {
	var b [8]byte
	binary.LittleEndian.PutUint32(b[0:4], uint32(args[3]))
	binary.LittleEndian.PutUint32(b[4:8], uint32(args[4]))
	return math.Float64frombits(binary.LittleEndian.Uint64(b[:]))
}

// TestTracePinnedPl0014StealRoll replays every capture record through the
// steal roll. The defense feeds stealSlot with its steal rates and the offense
// with its turnover rates, each with live energy. The capture's one raw draw
// replays through the rng the engine draws from. Per record the test asserts
// that the turnover pool equals the captured roll range bit for bit and that
// stealSlot returns the captured ret exactly. The capture cannot tell whether
// the steal side floors negative energy at 0 before the 1.0 cap: both forms
// give the same ret on every record, so the port keeps fatigueFactor. It also
// requires the capture to cover a miss, a steal, and a defense over the cap.
func TestTracePinnedPl0014StealRoll(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0014.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	var misses, steals, capped int
	for i, rec := range c.Records {
		in, out, err := decodePl0014Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		def := make([]stealRollInput, 5)
		off := make([]stealRollInput, 5)
		for k := range def {
			d, o := in.Players[k], in.Players[k+5]
			def[k] = stealRollInput{rate: *d.Stl, energy: *d.Energy}
			off[k] = stealRollInput{rate: *o.Tov, energy: *o.Energy}
		}
		param := pl0014Param(in.Args)

		if got := turnoverRange(off); got != *in.Rolls[0].Range {
			t.Fatalf("record %d: turnover pool %v, capture range %v", i, got, *in.Rolls[0].Range)
		}

		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := stealSlot(def, off, param, r.Raw())
		if d := r.Draws(); len(d) != 1 || d[0].API != "raw" || d[0].Value != in.Rand[0] {
			t.Fatalf("record %d: draws %+v, want one raw %d", i, d, in.Rand[0])
		}
		if got != *out.Ret {
			t.Fatalf("record %d: steal slot %d, capture ret %d", i, got, *out.Ret)
		}

		if _, total := stealTerms(def); total > stealCap(param) {
			capped++
		}
		if got == 0 {
			misses++
		} else {
			steals++
		}
	}
	if misses == 0 || steals == 0 || capped == 0 {
		t.Fatalf("capture must cover a miss, a steal and a capped defense, got %d misses, %d steals, %d capped", misses, steals, capped)
	}
}
