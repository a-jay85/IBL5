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
// the stored possession time, the redraw flag, the clock, the period and the
// fast-break flag, plus the raw draws in order.
type pl0019In struct {
	Flag   *int         `json:"flag"`
	Code   *int         `json:"code"`
	PT     *float64     `json:"pt"`
	B30    *int         `json:"b30"`
	Clock  *int         `json:"clock"`
	Period *int         `json:"period"`
	Fast   *int         `json:"fastbreak"`
	Branch string       `json:"branch"`
	Draws  []pl0019Draw `json:"draws"`
	Rand   []int        `json:"rand"`
}

// pl0019Out is one capture output. ClockAfter, B30After and FastAfter are the
// clock, the redraw flag and the fast-break flag after the update. Step is the
// step the update took, and DrawTags names its draws in order. Ret is the
// register the routine leaves at return: the period when the step was a quick
// putback or the clock rolled the period, the clock otherwise.
type pl0019Out struct {
	Ret        *int     `json:"ret"`
	ClockAfter *int     `json:"clock_after"`
	B30After   *int     `json:"b30_after"`
	FastAfter  *int     `json:"fastbreak_after"`
	Step       *int     `json:"step"`
	DrawTags   []string `json:"draw_tags"`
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
	case in.Clock == nil || in.Period == nil || in.Fast == nil:
		return in, out, errors.New("capture in lacks clock, period or fastbreak; port blocked")
	case len(in.Draws) != len(in.Rand):
		return in, out, fmt.Errorf("capture in logs %d draw sites for %d rand values", len(in.Draws), len(in.Rand))
	case out.Ret == nil || out.ClockAfter == nil || out.B30After == nil:
		return in, out, errors.New("capture out lacks ret, clock_after or b30_after; port blocked")
	case out.FastAfter == nil || out.Step == nil || out.DrawTags == nil:
		return in, out, errors.New("capture out lacks fastbreak_after, step or draw_tags; port blocked")
	case len(out.DrawTags) != len(in.Draws):
		return in, out, fmt.Errorf("capture out tags %d draws for %d logged draw sites", len(out.DrawTags), len(in.Draws))
	}
	return in, out, nil
}

// TestTracePinnedPl0019ClockUpdate replays every capture record through
// advanceClock with the record's rand values as the RNG stream. It asserts
// exact equality on the step, the clock after, the redraw flag after and the
// returned register, and that the fast-break flag passes through untouched. It
// also checks that the port makes exactly the logged draws, in order, under the
// logged labels.
func TestTracePinnedPl0019ClockUpdate(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0019.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	counts := map[string]int{}
	for i, rec := range c.Records {
		in, out, err := decodePl0019Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		gc := gameClock{period: *in.Period, clock: *in.Clock, forceRedraw: *in.B30 == 1}
		putback := *in.Flag == 1
		step := gc.advanceClock(putback, *in.Code, *in.PT, r)

		// The capture's step is the clock before minus the clock after, so on a
		// period roll it reads the clock reset, not the step. There the step
		// must run the clock out; everywhere else it must match exactly.
		if *out.Step != *in.Clock-*out.ClockAfter {
			t.Fatalf("record %d (%s): capture step %d is not clock %d minus clock after %d", i, in.Branch, *out.Step, *in.Clock, *out.ClockAfter)
		}
		if gc.periodEnded {
			if step < *in.Clock {
				t.Fatalf("record %d (%s): period rolled on step %d with %d seconds left", i, in.Branch, step, *in.Clock)
			}
		} else if step != *out.Step {
			t.Fatalf("record %d (%s): step %d, capture %d", i, in.Branch, step, *out.Step)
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
		// advanceClock takes no fast-break input and has no fast-break output,
		// so the flag must come out as it went in.
		if *out.FastAfter != *in.Fast {
			t.Fatalf("record %d (%s): fast-break flag %d went in, %d came out", i, in.Branch, *in.Fast, *out.FastAfter)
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
			if out.DrawTags[k] != dw.Tag {
				t.Fatalf("record %d: draw %d tagged %q in out, %q in in", i, k, out.DrawTags[k], dw.Tag)
			}
			counts[dw.Tag]++
		}
		if gc.periodEnded {
			counts["period_roll"]++
		}
		if *in.Fast == 1 {
			counts["fastbreak_set"]++
		}
	}
	for _, key := range []string{"flag3", "push3", "hc_raw", "hc_redraw", "b30_redraw", "period_roll", "fastbreak_set"} {
		if counts[key] == 0 {
			t.Fatalf("no record exercises %s, so that path is unpinned", key)
		}
	}
	t.Logf("pinned %d capture records: %v (the quick-putback undo past period 4 is not in the capture)", len(c.Records), counts)
}
