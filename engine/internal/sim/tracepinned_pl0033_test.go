package sim

import (
	"encoding/json"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0033In is one capture input: the routine's argument slots and the raw
// draws it took. The hook logs each slot as a whole 32-bit word.
type pl0033In struct {
	Args []int64 `json:"args"`
	Rand []int   `json:"rand"`
}

// pl0033Out is one capture output: the integer return register.
type pl0033Out struct {
	Ret *int64 `json:"ret"`
}

// Argument slots of the made flag, the and-one flag, and the return buffer.
// Both flags are one-byte params. The hook logs the whole slot, and one
// caller leaves a pointer in the made slot whose low byte is 0, so only the
// low byte counts, compared with 1 the way JSB compares it.
const (
	pl0033MadeSlot   = 4
	pl0033AndOneSlot = 7
	pl0033RetBufSlot = 2
)

type pl0033Record struct {
	in     pl0033In
	ret    int64
	made   bool
	andOne bool
}

func decodePl0033Record(inRaw, outRaw json.RawMessage) (pl0033Record, error) {
	var rec pl0033Record
	var out pl0033Out
	if err := json.Unmarshal(inRaw, &rec.in); err != nil {
		return rec, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return rec, fmt.Errorf("decode out: %w", err)
	}
	if len(rec.in.Args) <= pl0033AndOneSlot {
		return rec, fmt.Errorf("capture in carries %d args, want more than %d; port blocked", len(rec.in.Args), pl0033AndOneSlot)
	}
	if rec.in.Rand == nil {
		return rec, fmt.Errorf("capture in carries no rand list; port blocked")
	}
	if out.Ret == nil {
		return rec, fmt.Errorf("capture out carries no ret; port blocked")
	}
	rec.ret = *out.Ret
	rec.made = byte(rec.in.Args[pl0033MadeSlot]) == 1
	rec.andOne = byte(rec.in.Args[pl0033AndOneSlot]) == 1
	return rec, nil
}

// TestTracePinnedPl0033MadeShotTextDraw replays every capture record through
// madeShotTextDraw. Per record it asserts exact equality on the draw count,
// each draw's API, value and label, and the returned scaled value. The routine
// returns its text through a buffer the caller passes, so out.ret is that
// buffer's address. It always equals the buffer argument, and the test checks
// that as a capture-shape check; the port has no value to compare it with.
func TestTracePinnedPl0033MadeShotTextDraw(t *testing.T) {
	if got := DrawSites["sim.madeShotTextDraw"]; got != "FUN_005c6100" {
		t.Fatalf("DrawSites[sim.madeShotTextDraw] = %q, want FUN_005c6100", got)
	}
	c := jsbtrace.MustLoad(t, "pl-0033.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	drew := 0
	for i, raw := range c.Records {
		rec, err := decodePl0033Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if rec.ret != rec.in.Args[pl0033RetBufSlot] {
			t.Fatalf("record %d: ret %d, return-buffer arg %d", i, rec.ret, rec.in.Args[pl0033RetBufSlot])
		}
		r, err := rng.NewReplay(rec.in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		u, ok := madeShotTextDraw(r, rec.made, rec.andOne)

		d := r.Draws()
		if len(d) != len(rec.in.Rand) {
			t.Fatalf("record %d (made %v, and-one %v): took %d draws, capture holds %d", i, rec.made, rec.andOne, len(d), len(rec.in.Rand))
		}
		for j := range d {
			if d[j].API != "raw" || d[j].Value != rec.in.Rand[j] || d[j].Caller != "sim.madeShotTextDraw" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d from sim.madeShotTextDraw", i, j, d[j], rec.in.Rand[j])
			}
		}
		if ok != (len(rec.in.Rand) == 1) {
			t.Fatalf("record %d: drew %v, capture holds %d draws", i, ok, len(rec.in.Rand))
		}
		want := 0.0
		if ok {
			want = float64(rec.in.Rand[0]) / 32768
			drew++
		}
		if u != want {
			t.Fatalf("record %d: value %v, want %v", i, u, want)
		}
	}
	if drew == 0 {
		t.Fatal("no capture record took a draw")
	}
	t.Logf("pinned %d capture records, %d with a draw", len(c.Records), drew)
}

// TestTracePinnedPl0033LiveDraw pins where the live 2pt paths take the draw.
// On each path it finds a stream that makes a 2, then forces the and-one roll
// to fire. The draw right after the and-one roll must be the text draw, raw
// and labeled FUN_005c6100, and the foul draw follows it. Every capture draw
// put in that slot keeps the total draw count. With the and-one roll forced
// to miss, no text draw happens.
func TestTracePinnedPl0033LiveDraw(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0033.jsonl")
	var capDraws []int
	for i, raw := range c.Records {
		rec, err := decodePl0033Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		capDraws = append(capDraws, rec.in.Rand...)
	}
	if len(capDraws) == 0 {
		t.Fatal("capture holds no draws")
	}
	for _, p := range pl0031Paths() {
		base, _, andOne, _ := pl0031MadeTwoStream(t, p.run)

		miss := append([]int(nil), base...)
		miss[andOne] = 1639 // 1639/32768 is just over the and-one cut
		r, err := rng.NewReplay(miss)
		if err != nil {
			t.Fatalf("%s: replay: %v", p.name, err)
		}
		p.run(r)
		for j, dr := range r.Draws() {
			if dr.Caller == "sim.madeShotTextDraw" {
				t.Fatalf("%s: draw %d is a text draw with the and-one roll missed", p.name, j)
			}
		}

		n := -1
		for _, v := range capDraws {
			values := append([]int(nil), base...)
			values[andOne] = 0
			values[andOne+1] = v
			r, err := rng.NewReplay(values)
			if err != nil {
				t.Fatalf("%s: replay: %v", p.name, err)
			}
			p.run(r)
			d := r.Draws()
			if n < 0 {
				n = len(d)
			} else if len(d) != n {
				t.Fatalf("%s: text draw %d: took %d draws, first replay took %d", p.name, v, len(d), n)
			}
			if got := d[andOne]; got.Caller != "sim.andOneMadeTwoRoll" {
				t.Fatalf("%s: draw %d = %+v, want the and-one roll", p.name, andOne, got)
			}
			if got := d[andOne+1]; got.API != "raw" || got.Value != v || got.Caller != "sim.madeShotTextDraw" || DrawSites[got.Caller] != "FUN_005c6100" {
				t.Fatalf("%s: draw %d = %+v, want raw %d from sim.madeShotTextDraw (FUN_005c6100)", p.name, andOne+1, got, v)
			}
			if got := d[andOne+2]; got.API != "raw" || got.Caller != "sim.shootingFoulDraw" || DrawSites[got.Caller] != "FUN_005c6100" {
				t.Fatalf("%s: draw %d = %+v, want the raw foul draw from sim.shootingFoulDraw (FUN_005c6100)", p.name, andOne+2, got)
			}
		}
	}
}
