package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0029Player is one defender as the capture logs it. The routine reads only
// dd0, the defender's Confidence-projected STL/MIN×44.
type pl0029Player struct {
	DD0 *float64 `json:"dd0"`
}

// pl0029In is one capture input: the raw draws, the live league STL/48 the
// cap reads, and the five defenders in lineup order.
type pl0029In struct {
	Rand        []int          `json:"rand"`
	LeagueSTL48 *float64       `json:"league_stl48"`
	Players     []pl0029Player `json:"players"`
}

// pl0029Out is one capture output: the value summed for each defender, the
// cap base, the running total before the cap, the five running-sum slots
// after the cap, the returned double, and whether the cap fired.
type pl0029Out struct {
	PerPlayer []float64 `json:"per_player"`
	CapBase   *float64  `json:"cap_base"`
	PreTotal  *float64  `json:"pre_total"`
	Prefix    []float64 `json:"prefix"`
	Ret       *float64  `json:"ret"`
	Capped    *bool     `json:"capped"`
}

// stl returns the five defenders' dd0 values in lineup order.
func (in pl0029In) stl() [5]float64 {
	var v [5]float64
	for i, p := range in.Players {
		v[i] = *p.DD0
	}
	return v
}

// decodePl0029Record decodes one record and fails loudly when a field the
// test reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0029Record(inRaw, outRaw json.RawMessage) (pl0029In, pl0029Out, error) {
	var in pl0029In
	var out pl0029Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) == 0:
		return in, out, errors.New("capture in carries no rand draw; port blocked")
	case in.LeagueSTL48 == nil:
		return in, out, errors.New("capture in carries no league_stl48; port blocked")
	case len(in.Players) != 5:
		return in, out, fmt.Errorf("capture in carries %d players, want 5; port blocked", len(in.Players))
	case len(out.PerPlayer) != 5:
		return in, out, fmt.Errorf("capture out carries %d per_player values, want 5; port blocked", len(out.PerPlayer))
	case out.CapBase == nil:
		return in, out, errors.New("capture out carries no cap_base; port blocked")
	case out.PreTotal == nil:
		return in, out, errors.New("capture out carries no pre_total; port blocked")
	case len(out.Prefix) != 5:
		return in, out, fmt.Errorf("capture out carries %d prefix slots, want 5; port blocked", len(out.Prefix))
	case out.Ret == nil:
		return in, out, errors.New("capture out carries no ret; port blocked")
	case out.Capped == nil:
		return in, out, errors.New("capture out carries no capped; port blocked")
	}
	for i, p := range in.Players {
		if p.DD0 == nil {
			return in, out, fmt.Errorf("capture in player %d carries no dd0; port blocked", i)
		}
	}
	return in, out, nil
}

// TestTracePinnedPl0029DefMatchupQuality replays every capture record through
// defMatchupQuality and asserts exact equality on the one raw draw, the five
// summed values, the cap base, the pre-cap total, all five running-sum slots
// after the cap, the cap flag, and the returned double. It also pins the
// capture's league STL/48 to stealCapLeagueSTL48, the value the live call
// reads. The cap base never changes across the capture because the league
// STL/48 is fixed for the whole run.
func TestTracePinnedPl0029DefMatchupQuality(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0029.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	pathCount := map[bool]int{}
	for i, rec := range c.Records {
		in, out, err := decodePl0029Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if *in.LeagueSTL48 != stealCapLeagueSTL48 {
			t.Fatalf("record %d: league_stl48 %v, stealCapLeagueSTL48 %v", i, *in.LeagueSTL48, stealCapLeagueSTL48)
		}
		if got := *in.LeagueSTL48 * defQualityCapTeamMult; got != *out.CapBase {
			t.Fatalf("record %d: cap base %v, capture %v", i, got, *out.CapBase)
		}
		stl := in.stl()
		for j := range stl {
			if stl[j] != out.PerPlayer[j] {
				t.Fatalf("record %d: summed value %d = %v, capture per_player %v", i, j, stl[j], out.PerPlayer[j])
			}
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := defMatchupQuality(stl, *in.LeagueSTL48, r)

		d := r.Draws()
		if len(d) != len(in.Rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(in.Rand))
		}
		for j := range d {
			if d[j].Value != in.Rand[j] || d[j].API != "raw" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d", i, j, d[j], in.Rand[j])
			}
		}
		if got.total != *out.PreTotal {
			t.Fatalf("record %d: total %v, capture pre_total %v", i, got.total, *out.PreTotal)
		}
		for j := range got.slots {
			if got.slots[j] != out.Prefix[j] {
				t.Fatalf("record %d: slot %d = %v, capture prefix %v (capped %v)", i, j, got.slots[j], out.Prefix[j], *out.Capped)
			}
		}
		if got.capped != *out.Capped {
			t.Fatalf("record %d: capped %v, capture %v", i, got.capped, *out.Capped)
		}
		if got.value != *out.Ret {
			t.Fatalf("record %d: value %v, capture ret %v", i, got.value, *out.Ret)
		}
		pathCount[got.capped]++
	}
	if pathCount[true] == 0 || pathCount[false] == 0 {
		t.Fatalf("capture must exercise both paths; counts = %v", pathCount)
	}
	t.Logf("pinned %d capture records; capped=%d uncapped=%d", len(c.Records), pathCount[true], pathCount[false])
}

func TestDefMatchupQualityCapRescale(t *testing.T) {
	r, err := rng.NewReplay([]int{0})
	if err != nil {
		t.Fatal(err)
	}
	got := defMatchupQuality([5]float64{4, 4, 4, 4, 4}, 2.0, r)
	if !got.capped || got.total != 20 || got.value != (15.0/20.0)*20.0 {
		t.Fatalf("got %+v, want capped total 20 value 15", got)
	}
}

func TestDefMatchupQualityExhaustedStreamPanics(t *testing.T) {
	r, err := rng.NewReplay(nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		v := recover()
		if _, ok := v.(*rng.ExhaustedError); !ok {
			t.Fatalf("recovered %v, want *rng.ExhaustedError", v)
		}
	}()
	defMatchupQuality([5]float64{}, 2.0, r)
	t.Fatal("no panic on an empty stream")
}

func TestPl0029DecodeRejectsMissingFields(t *testing.T) {
	const players = `"players":[{"dd0":1},{"dd0":2},{"dd0":3},{"dd0":4},{"dd0":5}]`
	const in = `{"rand":[3],"league_stl48":2,` + players + `}`
	const five = `[1,3,6,10,15]`
	const out = `{"per_player":[1,2,3,4,5],"cap_base":10,"pre_total":15,"prefix":` + five + `,"ret":15,"capped":false}`
	cases := []struct {
		name, in, out, wantErr string
	}{
		{"missing rand", `{"league_stl48":2,` + players + `}`, out, "rand"},
		{"missing league", `{"rand":[3],` + players + `}`, out, "league_stl48"},
		{"short players", `{"rand":[3],"league_stl48":2,"players":[{"dd0":1}]}`, out, "players"},
		{"player without dd0", `{"rand":[3],"league_stl48":2,"players":[{"dd0":1},{"dd0":2},{"dd0":3},{"dd0":4},{"dd8":5}]}`, out, "dd0"},
		{"short per_player", in, `{"per_player":[1],"cap_base":10,"pre_total":15,"prefix":` + five + `,"ret":15,"capped":false}`, "per_player"},
		{"missing cap_base", in, `{"per_player":[1,2,3,4,5],"pre_total":15,"prefix":` + five + `,"ret":15,"capped":false}`, "cap_base"},
		{"missing pre_total", in, `{"per_player":[1,2,3,4,5],"cap_base":10,"prefix":` + five + `,"ret":15,"capped":false}`, "pre_total"},
		{"short prefix", in, `{"per_player":[1,2,3,4,5],"cap_base":10,"pre_total":15,"prefix":[1],"ret":15,"capped":false}`, "prefix"},
		{"near-miss ret key", in, `{"per_player":[1,2,3,4,5],"cap_base":10,"pre_total":15,"prefix":` + five + `,"retval":15,"capped":false}`, "ret"},
		{"missing capped", in, `{"per_player":[1,2,3,4,5],"cap_base":10,"pre_total":15,"prefix":` + five + `,"ret":15}`, "capped"},
		{"well formed", in, out, ""},
	}
	for _, tc := range cases {
		_, _, err := decodePl0029Record(json.RawMessage(tc.in), json.RawMessage(tc.out))
		if tc.wantErr == "" {
			if err != nil {
				t.Errorf("%s: unexpected error %v", tc.name, err)
			}
			continue
		}
		if err == nil || !strings.Contains(err.Error(), tc.wantErr) {
			t.Errorf("%s: err = %v, want one naming %q", tc.name, err, tc.wantErr)
		}
	}
}

// TestTracePinnedPl0029LiveDraw pins the live wiring of the defensive lineup
// sum. For every capture record it replays the record's draws through
// andOneAndFoulWeights on the rating path (no DF0, so no and-one redraw and
// no foul floor redraw). The call must take exactly the one capture draw,
// as a raw draw from sim.randInt, whose DrawSites label is FUN_0047f5a0.
func TestTracePinnedPl0029LiveDraw(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0029.jsonl")
	off, defenders, def := team18VsTeam2(t)
	noDF0 := *def
	noDF0.DF0 = nil
	for i, rec := range c.Records {
		in, _, err := decodePl0029Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		for _, halfCourt := range []bool{true, false} {
			r, err := rng.NewReplay(in.Rand)
			if err != nil {
				t.Fatalf("record %d: replay: %v", i, err)
			}
			andOneAndFoulWeights(off[0], off, defenders, &noDF0, staticBucket3League, 0.2, 0.2, 0.5, 0.1, halfCourt, r)
			d := r.Draws()
			if len(d) != len(in.Rand) {
				t.Fatalf("record %d halfCourt=%v: took %d draws, capture holds %d", i, halfCourt, len(d), len(in.Rand))
			}
			for j := range d {
				if d[j].API != "raw" || d[j].Value != in.Rand[j] || d[j].Caller != "sim.randInt" {
					t.Fatalf("record %d halfCourt=%v: draw %d = %+v, want raw %d from sim.randInt", i, halfCourt, j, d[j], in.Rand[j])
				}
				if got := DrawSites[d[j].Caller]; got != "FUN_0047f5a0" {
					t.Fatalf("record %d: DrawSites[%q] = %q, want FUN_0047f5a0", i, d[j].Caller, got)
				}
			}
		}
	}
}
