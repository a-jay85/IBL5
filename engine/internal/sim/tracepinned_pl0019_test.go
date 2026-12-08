package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0019Draw is one draw the capture logged: the site tag says which step
// class or redraw made it.
type pl0019Draw struct {
	Tag string `json:"tag"`
	Arg int    `json:"arg"`
}

// pl0019In is one capture input: the quick-putback flag, the possession code,
// the stored possession time, the redraw flag, the clock and the period, plus
// the draw sites and the raw draws in order.
type pl0019In struct {
	Flag   *int         `json:"flag"`
	Code   *int         `json:"code"`
	PT     *float64     `json:"pt"`
	B30    *int         `json:"b30"`
	Clock  *int         `json:"clock"`
	Period *int         `json:"period"`
	Branch string       `json:"branch"`
	Draws  []pl0019Draw `json:"draws"`
	Rand   []int        `json:"rand"`
	// ReadErrors lists the fields the hook failed to read. A record with any
	// entry is too thin to pin, so the decoder rejects it.
	ReadErrors []json.RawMessage `json:"read_errors"`
}

// pl0019Out is one capture output. ClockAfter and B30After are the clock and
// the redraw flag after the update. Ret is the register the routine leaves at
// return: the period when the step was a quick putback or the clock rolled the
// period, the clock otherwise.
type pl0019Out struct {
	Ret        *int `json:"ret"`
	ClockAfter *int `json:"clock_after"`
	B30After   *int `json:"b30_after"`
}

// pl0019DrawLabel maps each capture draw tag to the JSB label the port's draw
// must carry.
var pl0019DrawLabel = map[string]string{
	"flag3":      "FUN_0047f5a0",
	"push3":      "FUN_0047f5a0",
	"hc_raw":     "FUN_005c6100",
	"hc_redraw":  "FUN_0047f5a0",
	"b30_redraw": "FUN_0047f5a0",
}

// decodePl0019Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0019Record(inRaw, outRaw json.RawMessage) (pl0019In, pl0019Out, error) {
	var in pl0019In
	var out pl0019Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case in.Flag == nil || in.Code == nil || in.PT == nil || in.B30 == nil:
		return in, out, errors.New("capture in lacks flag, code, pt or b30; port blocked")
	case in.Clock == nil || in.Period == nil:
		return in, out, errors.New("capture in lacks clock or period; port blocked")
	case len(in.ReadErrors) != 0:
		return in, out, fmt.Errorf("capture in logs %d read errors; port blocked", len(in.ReadErrors))
	case len(in.Draws) != len(in.Rand):
		return in, out, fmt.Errorf("capture in logs %d draw sites for %d rand values", len(in.Draws), len(in.Rand))
	case out.Ret == nil || out.ClockAfter == nil || out.B30After == nil:
		return in, out, errors.New("capture out lacks ret, clock_after or b30_after; port blocked")
	}
	return in, out, nil
}

// TestTracePinnedPl0019ClockUpdate replays every capture record through
// advanceClock with the record's rand values as the RNG stream. It asserts
// exact equality on the step, the clock after, the redraw flag after and the
// returned register, and that the port makes exactly the logged draws, in
// order, under the logged labels. It also checks that every record's stored
// possession time equals the one the live game loop feeds the clock step, and
// that every quick-putback step equals the live kept-board step, so the replay
// and the live engine cannot drift apart.
func TestTracePinnedPl0019ClockUpdate(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0019.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	livePT := resolveBaseTimeMid(Options{})
	counts := map[string]int{}
	for i, rec := range c.Records {
		in, out, err := decodePl0019Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if *in.PT != livePT {
			t.Fatalf("record %d (%s): stored possession time %v, live engine runs %v", i, in.Branch, *in.PT, livePT)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		gc := gameClock{period: *in.Period, clock: *in.Clock, forceRedraw: *in.B30 == 1}
		putback := *in.Flag == 1
		step := gc.advanceClock(putback, *in.Code, *in.PT, r)

		// The step is the clock before minus the clock after. On a period roll
		// the clock after reads the reset, and on an undone quick-putback roll
		// past period 4 it reads 1, so there the step must run the clock out;
		// everywhere else it must match exactly.
		undone := putback && !gc.periodEnded && step >= *in.Clock
		if gc.periodEnded || undone {
			if step < *in.Clock {
				t.Fatalf("record %d (%s): period rolled on step %d with %d seconds left", i, in.Branch, step, *in.Clock)
			}
		} else if want := *in.Clock - *out.ClockAfter; step != want {
			t.Fatalf("record %d (%s): step %d, capture %d", i, in.Branch, step, want)
		}
		if gc.clock != *out.ClockAfter {
			t.Fatalf("record %d (%s): clock after %d, capture %d", i, in.Branch, gc.clock, *out.ClockAfter)
		}
		b30After := 0
		if gc.forceRedraw {
			b30After = 1
		}
		if b30After != *out.B30After {
			t.Fatalf("record %d (%s): redraw flag after %d, capture %d", i, in.Branch, b30After, *out.B30After)
		}
		wantRet := gc.clock
		if putback || gc.periodEnded {
			wantRet = gc.period
		}
		if wantRet != *out.Ret {
			t.Fatalf("record %d (%s): ret %d, capture %d", i, in.Branch, wantRet, *out.Ret)
		}

		d := r.Draws()
		if len(d) != len(in.Rand) {
			t.Fatalf("record %d (%s): port made %d draws, capture logged %d", i, in.Branch, len(d), len(in.Rand))
		}
		for k, dw := range in.Draws {
			want, ok := pl0019DrawLabel[dw.Tag]
			if !ok {
				t.Fatalf("record %d: unknown draw tag %q", i, dw.Tag)
			}
			if d[k].API != "raw" || d[k].Value != in.Rand[k] || DrawSites[d[k].Caller] != want {
				t.Fatalf("record %d: draw %d %+v, want raw %d labeled %s (%s)", i, k, d[k], in.Rand[k], want, dw.Tag)
			}
			counts[dw.Tag]++
		}
		if gc.periodEnded {
			counts["period_roll"]++
		}
		if undone {
			counts["putback_undo"]++
		}

		// The live engine takes a kept offensive board's clock step in
		// reboundTail, not through advanceClock. Replay the same draw through
		// that step's bound so the live step cannot drift from the capture.
		if putback && *in.B30 == 0 && !gc.periodEnded && !undone {
			lr, err := rng.NewReplay(in.Rand)
			if err != nil {
				t.Fatalf("record %d: live replay: %v", i, err)
			}
			if live := randInt(lr, retainedBoardClockMax); live != step {
				t.Fatalf("record %d (%s): live kept-board step %d, capture %d", i, in.Branch, live, step)
			}
			counts["live_putback"]++
		}
	}
	// putback_undo is not required: it needs a quick putback that runs out the
	// clock after period 4, and the capture at f9f6323 holds none. A record
	// that does run one is still checked above.
	for _, key := range []string{"flag3", "push3", "hc_raw", "hc_redraw", "b30_redraw", "period_roll", "live_putback"} {
		if counts[key] == 0 {
			t.Fatalf("no record exercises %s, so that path is unpinned", key)
		}
	}
	t.Logf("pinned %d capture records: %v", len(c.Records), counts)
}
