package main

import "testing"

func TestCheckDraws(t *testing.T) {
	raw := func(fn string) engDraw { return engDraw{fn: fn, caller: "c." + fn, api: "raw"} }
	cases := []struct {
		name     string
		jsb      []string
		eng      []engDraw
		kind     string
		index    int
		jsbFn    string
		engineFn string
		target   string
		note     string
	}{
		{name: "match", jsb: []string{"A", "B"}, eng: []engDraw{raw("A"), raw("B")}, index: 0},
		{name: "engine_short", jsb: []string{"A", "B"}, eng: []engDraw{raw("A")},
			kind: "missing-draw", index: 1, jsbFn: "B", target: "B"},
		{name: "exhausted", jsb: []string{"A"}, eng: []engDraw{raw("A"), {fn: "B", api: "raw", exhausted: true}},
			kind: "extra-draw", index: 1, engineFn: "B", target: "B"},
		{name: "lookahead_missing", jsb: []string{"B", "A"}, eng: []engDraw{raw("A"), raw("B")},
			kind: "missing-draw", index: 0, jsbFn: "B", engineFn: "A", target: "B"},
		{name: "lookahead_extra", jsb: []string{"A", "C"}, eng: []engDraw{raw("B"), raw("A")},
			kind: "extra-draw", index: 0, jsbFn: "A", engineFn: "B", target: "B"},
		{name: "value_use", jsb: []string{"A"}, eng: []engDraw{{fn: "A", api: "float64"}},
			kind: "value-use", index: 0, jsbFn: "A", engineFn: "A", target: "A"},
		{name: "caller_mismatch", jsb: []string{"A", "B"}, eng: []engDraw{raw("C"), raw("D")},
			kind: "value-use", index: 0, jsbFn: "A", engineFn: "C", target: "A", note: "caller-mismatch"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			got := checkDraws(c.jsb, c.eng)
			if c.kind == "" {
				if !got.Match || got.MatchedDraws != len(c.jsb) || got.TotalDraws != len(c.jsb) {
					t.Fatalf("got %+v, want a full match", got)
				}
				return
			}
			if got.Match || got.Kind != c.kind || got.Index != c.index || got.JSBFn != c.jsbFn ||
				got.EngineFn != c.engineFn || got.Target != c.target || got.Note != c.note {
				t.Fatalf("got %+v, want kind %q index %d jsb_fn %q engine_fn %q target %q note %q",
					got, c.kind, c.index, c.jsbFn, c.engineFn, c.target, c.note)
			}
		})
	}
}
